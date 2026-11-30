"""Repair feedback: one value given two representations (cJSON's strdup), and the free set of a
pinned repair, which must include the other users of what the conflict lets change."""
import sys
from pathlib import Path

from semadapt.mtypes.c_to_rust import check_proposal, lower_source
from semadapt.mtypes.report import repair_prompt, representation_groups

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval" / "mtypes_llm"))
from run import blamed  # noqa: E402

SRC = r"""
struct item { char *name; };
char *dup(const char *s);
void set_name(struct item *it, const char *s) { it->name = dup(s); }
char *label(const char *s) { char *out = dup(s); return out; }
int other(int x) { return x + 1; }
"""

DOC = {"structs": {"item": {"rust": "Item", "fields": {"name": "Option<Vec<u8>>"}}},
       "functions": {"dup": {"params": {"s": "&str"}, "ret": "Option<String>"},
                     "set_name": {"params": {"it": "&mut Item", "s": "&str"}, "ret": "()"},
                     "label": {"params": {"s": "&str"}, "ret": "Option<String>", "locals": {"out": "Option<String>"}},
                     "other": {"params": {"x": "i32"}, "ret": "i32"}}}


def _check():
    return check_proposal(lower_source(SRC), DOC)


def test_one_value_two_representations_is_reported_once():
    _, _, res, pr, gen = _check()
    assert res.status == "rejected"
    groups = representation_groups(res, pr, gen)
    assert len(groups) == 1 and set(groups[0]) == {"text", "bytes"}
    names = {(m.func, m.kind, m.name) for ms in groups[0].values() for m in ms}
    assert ("item", "field", "name") in names and ("label", "local", "out") in names
    fb = repair_prompt(res, pr, gen, DOC)
    assert "Representation choices" in fb and "field Item.name (Option<Vec<u8>>)" in fb
    assert "out in label (Option<String>)" in fb


def test_free_set_includes_the_other_users():
    _, _, res, pr, gen = _check()
    f0, _ = blamed(res, pr, DOC)
    f1, s1 = blamed(res, pr, DOC, gen)
    assert f0 <= f1
    assert {"dup", "set_name", "label"} <= f1 and "item" in s1     # every slot of the string value
    assert "other" not in f1                                        # unrelated parts stay pinned
