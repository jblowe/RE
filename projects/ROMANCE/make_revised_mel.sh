grep '<gl>' *.data.xml | cut -f2 -d ':' | sort | uniq > m1
perl -ne 'chomp;print "<mel id=\"romXXX\">$_</mel>\n"' m1 > m2
perl -pe 'if (/id=/) {$i++};$x=sprintf("%03d", $i);s/XXX/$x/' m2 > m4
echo '<?xml version="1.0" encoding="utf-8"?><semantics>' > m5
echo '</semantics>' > m6
cat m5 m4 m6 > m7
xmllint --format m7 > ROMANCE.revised.mel.xml
rm m?

