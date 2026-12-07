#!/usr/bin/env bash
#
# LOLOISH: make RE-ready XML for the tree in LOLOISH.tree.preset.toml
#
#   PLB = PL, WB
#   PL  = SYI, NYI, and the TSR languages (akT lhT lcT woT saT ahiT naT liT biT mpiT moT)
#   SYI = Akha HaniW HaniL Khatu Pijo Haoni Mpi        (Hansson 1989; ILH8 table)
#   NYI = sani axi nesu lalo li nasu neisu nosu        (Chen Kang; CK5 table; tones written first)
#
# Inputs are the CSV files in csv/. They are built outside this repo by build_re_csv.py
# (LOLOISH source folder) and copied here unchanged; edit them there, not here.
# The top-level NYI/SYI *.u8.csv files are the earlier reference set and are not used.
#
#   csv/<T>.TOC.u8.csv + csv/<T>.classes.xml  ->  LOLOISH.<T>.correspondences.xml   (T = NYI SYI CYI PL PLB)
#   csv/<X>.TAB.u8.csv                        ->  LOLOISH.<language>.data.xml       (X = NYI SYI TSR WB PLol PLolDB)
#
# PLol and PLolDB are reference PL lexicons; they are not in the tree.
# The forms in the CSVs are already cleaned (whole-form parentheses removed, variants split),
# so the old perl fix-ups are no longer needed.
#
# Run:  ./pipeline.sh     then e.g.
#   (cd ../../src; python3 REcli.py upstream LOLOISH -p tree -t PLB -r tree)   # whole tree
#   (cd ../../src; python3 REcli.py upstream LOLOISH -p pl -t PL -r pl)        # up to PL only
#   (cd ../../src; python3 REcli.py upstream LOLOISH -p NYI -t NYI -r nyi)     # one subgroup in one step (NYI, SYI or CYI)
# CYI is the TSR table on its own (csv/CYI.TOC.u8.csv); in the tree the TSR languages go straight to PL.
# REcli wants -t even when -p is given. LOLOISH.pl.preset.toml leaves out PLB and WB:
# until the WB tone rows in PLB.TOC are filled in, the PLB level gives no sets.

set -e -x
cd "$(dirname "$0")"
SRC=../../src

# remove XML made by earlier runs (all generated, git-ignored); stale files such as
# NYI.correspondences.xml or NYI.li.data.xml would otherwise be found instead of the new ones
rm -f -- *.data.xml *.correspondences.xml

# correspondences
for T in NYI SYI CYI PL PLB; do
    python3 $SRC/csv_to_re.py csv/$T.TOC.u8.csv LOLOISH.$T.correspondences.xml csv/$T.classes.xml
done

# lexicons (csv_to_lexicon writes beside its input, so move them up into the project)
for X in NYI SYI TSR WB PLol PLolDB; do
    python3 $SRC/csv_to_lexicon.py csv/$X.TAB.u8.csv "1,0,2" LOLOISH
done
mv csv/*.data.xml .

exit 0
