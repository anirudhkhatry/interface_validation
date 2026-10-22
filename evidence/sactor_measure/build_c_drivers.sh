#!/bin/bash
# Rebuilds the C drivers of the CRUST-bench differential tests (reconstructed and checked: each reproduces its c_out.txt).
# Run from this directory. Needs the SACTOR CRUST-bench fork cloned at $CBENCH/.. (see README.md).
set -e
CBENCH=${CBENCH:-/tmp/crust-sactor/datasets/CRUST_bench/CBench}
gcc -O0 -w -I$CBENCH/2DPartInt/src/include  diff_2DPartInt_findcol_contacts/driver.c $CBENCH/2DPartInt/src/functions.c $CBENCH/2DPartInt/src/collisions.c  -lm -o diff_2DPartInt_findcol_contacts/cdrv
gcc -O0 -w -I$CBENCH/carrays/src  diff_carrays_circa/driver.c $CBENCH/carrays/src/carrays.c  -lm -o diff_carrays_circa/cdrv
gcc -O0 -w -I$CBENCH/cissy/src  diff_cissy_create_append/driver.c $CBENCH/cissy/src/csvfield.c $CBENCH/cissy/src/range.c $CBENCH/cissy/src/csvline.c  -lm -o diff_cissy_create_append/cdrv
gcc -O0 -w -I$CBENCH/fs_c  diff_fs_c_open_fnwrite/driver.c $CBENCH/fs_c/fs.c  -lm -o diff_fs_c_open_fnwrite/cdrv
gcc -O0 -w -I$CBENCH/hydra/src  diff_hydra_NewCommand_PrintCommand/driver.c $CBENCH/hydra/src/hydra.c  -lm -o diff_hydra_NewCommand_PrintCommand/cdrv
gcc -O0 -w -I$CBENCH/libbeaufort -I$CBENCH/libbeaufort/include -I$CBENCH/libbeaufort/src  diff_libbeaufort_tableau_ssize/driver.c $CBENCH/libbeaufort/src/decrypt.c $CBENCH/libbeaufort/src/encrypt.c $CBENCH/libbeaufort/src/tableau.c  -lm -o diff_libbeaufort_tableau_ssize/cdrv
gcc -O0 -w -I$CBENCH/Linear-Algebra-C  diff_Linear-Algebra-C_compose/driver.c $CBENCH/Linear-Algebra-C/matrix.c $CBENCH/Linear-Algebra-C/utils.c $CBENCH/Linear-Algebra-C/vector.c  -lm -o diff_Linear-Algebra-C_compose/cdrv
