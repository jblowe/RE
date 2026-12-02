<?xml version="1.0" encoding="utf-8"?>
<!--
  lex-common.xsl
  How a lexicon headword is written, shared by lexicon2table.xsl and
  lexicon2html.xsl.

  A headword element can hold cross-references (xcr), as Lexware writes them:

      <hw headword="true">²əpta<xcr n="1">²əpta ²tsʰje =lə</xcr><xcr n="2">ɔpta cʰje-lɔ</xcr></hw>

  Taking the string value of the <hw> would run the headword and its xcr
  together ("²əptaəpta..."). They are shown as the headword, then each xcr
  after a "[[" marker, in a muted span (hover it for its number n):

      ²əpta [[ ²əpta ²tsʰje =lə [[ ɔpta cʰje-lɔ

  REwww/diff_lexicon.py builds the same string for the diff view; keep them
  in step.

  The same goes for any other element that holds an xcr (a sub-entry's own <hw>,
  var, quot, ...), and a sub-entry (<sub>, <mode>) is written as its fields, one
  per line, instead of one run-together string. See field-value.
-->
<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" version="1.0">

  <!-- the headword proper: everything in the <hw> but its xcr elements -->
  <xsl:template name="hw-headword">
    <xsl:param name="hw" select="."/>
    <xsl:for-each select="$hw/node()[not(self::xcr)]"><xsl:value-of select="."/></xsl:for-each>
  </xsl:template>

  <!-- each xcr, after "[[" -->
  <xsl:template name="hw-xcrs">
    <xsl:param name="hw" select="."/>
    <xsl:for-each select="$hw/xcr">
      <span class="lex-xcr">
        <xsl:if test="@n"><xsl:attribute name="title">xcr <xsl:value-of select="@n"/></xsl:attribute></xsl:if>
        <xsl:text> [[ </xsl:text><xsl:value-of select="."/>
      </span>
    </xsl:for-each>
  </xsl:template>

  <xsl:template name="hw-inline">
    <xsl:param name="hw" select="."/>
    <xsl:call-template name="hw-headword"><xsl:with-param name="hw" select="$hw"/></xsl:call-template>
    <xsl:call-template name="hw-xcrs"><xsl:with-param name="hw" select="$hw"/></xsl:call-template>
  </xsl:template>

  <!-- The value of any field: a record (an element holding other fields, such as
       <sub> or <mode>) is its fields, each on its own line; anything else is its
       text followed by its xcr elements. Elements that only mark up text inside a
       field (<suffix>, <tbr>) do not make a record. -->
  <xsl:template name="field-value">
    <xsl:choose>
      <xsl:when test="*[not(self::xcr or self::suffix or self::tbr)]">
        <div class="lex-sub">
          <xsl:apply-templates select="*" mode="field"/>
        </div>
      </xsl:when>
      <xsl:otherwise>
        <xsl:call-template name="hw-inline"/>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:template>

  <xsl:template match="*" mode="field">
    <div class="lex-field">
      <span class="lex-fn"><xsl:value-of select="local-name()"/></span>
      <xsl:if test="@xml:lang"><small class="lex-fl"> (<xsl:value-of select="@xml:lang"/>)</small></xsl:if>
      <xsl:text> </xsl:text>
      <xsl:call-template name="field-value"/>
    </div>
  </xsl:template>

</xsl:stylesheet>
