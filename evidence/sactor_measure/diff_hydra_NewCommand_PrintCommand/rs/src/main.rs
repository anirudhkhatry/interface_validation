#[derive(Clone, Debug)]
pub struct Command {
    pub key: char,
    pub name: String,
    pub command: String,
    pub children: Option<Box<Command>>,
    pub next: Option<Box<Command>>,
}
pub fn new_command(key: char, name: Option<&str>, command: Option<&str>) -> Option<Box<Command>> {
    let name_string = name.unwrap_or_default().to_string();
    let command_string = command.unwrap_or_default().to_string();
    Some(Box::new(Command {
        key,
        name: name_string,
        command: command_string,
        children: None,
        next: None,
    }))
}
pub fn command_run(command: Option<&Command>) -> i32 {
    if let Some(c) = command {
        println!("{}", c.command);
        1
    } else {
        0
    }
}
use std::io::{self, Write};
pub fn PrintCommand(command: &Command) -> i32 {
    fn get_terminal_width() -> u16 {
        80
    }
    let width = get_terminal_width() as i32;
    let mut lines = 0;
    let mut stdout = io::stdout();
    if !command.name.is_empty() {
        writeln!(stdout, "\x1b[0;34m{}:\x1b[0m", command.name).unwrap();
        lines += 1;
    }
    let mut max_line_width = 0;
    let mut child = &command.children;
    while let Some(ref c) = child {
        let line_width = c.name.len() as i32;
        if line_width > max_line_width {
            max_line_width = line_width;
        }
        child = &c.next;
    }
    max_line_width += 5;
    max_line_width = std::cmp::min(max_line_width, width);
    let items_per_row = width / (max_line_width + 5);
    child = &command.children;
    let mut current_item = 0;
    while let Some(ref c) = child {
        current_item += 1;
        if c.children.is_some() {
            write!(
                stdout,
                "\x1b[0;33m{}\x1b[0m \x1b[0;35m\x1b[0m \x1b[0;34m+{:width$}\x1b[0m",
                c.key,
                c.name,
                width = max_line_width as usize
            )
            .unwrap();
        } else {
            write!(
                stdout,
                "\x1b[0;33m{}\x1b[0m \x1b[0;35m\x1b[0m  {:width$}",
                c.key,
                c.name,
                width = max_line_width as usize
            )
            .unwrap();
        }
        if current_item % items_per_row == 0 {
            writeln!(stdout).unwrap();
            lines += 1;
        }
        child = &c.next;
    }
    writeln!(stdout).unwrap();
    lines += 1;
    lines
}
fn main() {
    let a = new_command('k', None, None).unwrap();
    let b = new_command('k', Some(""), Some("")).unwrap();
    let la = PrintCommand(&a); let lb = PrintCommand(&b);
    let ra = command_run(Some(&a)); let rb = command_run(Some(&b));
    println!("Print(None name)={} Print(\"\" name)={} Run(None cmd)={} Run(\"\" cmd)={}", la, lb, ra, rb);
}
