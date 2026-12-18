<?xml version="1.0" encoding="utf-8"?>
<!--
  lexicon2lexware.xsl
  A lexicon shown the way Lexware files look: one band per line, the band's
  name, then its content. This is the inverse of src/Lex2XML.pl, which makes
  the XML from a Lexware file:

    Lexware                           XML                          shown here
    .hw  ³ajaŋ [[ ¹tʰaː ³ajaŋ-       <entry><hw headword="true">  .hw    ³ajaŋ [[ ¹tʰaː ³ajaŋ-
                                       ³ajaŋ<xcr n="1">...</xcr>
                                       </hw>
    gl   astray, go                   <gl>                         gl     astray, go
    ..hw ¹tʰaŋ ¹cãpɤ                  <sub><hw>                    ..hw   ¹tʰaŋ ¹cãpɤ
    1gl  thin out                     <mode level="1"><gl>         1gl    thin out
    [[ text                           <xcr n="i">text</xcr>        [[ text   (inline)
    <text>                            <tbr>text</tbr>              <text>
    * a comment                       <comment>* a comment</comment>

  The first element of an <entry> is its headword band, whatever it is called:
  it is set off by a blank line and starts with a single period. The entry's id
  is the hover text of that band. The first element of a <sub> starts with two
  periods; the bands of a <mode> start with its level.
-->
<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" version="1.0">

  <xsl:output method="html" indent="no" encoding="utf-8"/>

  <xsl:template match="/">
    <div class="lw-lexicon">
      <p class="text-muted small">n = <xsl:value-of select="count(lexicon/entry)"/></p>
      <xsl:apply-templates select="lexicon/*" mode="lw-top"/>
    </div>
  </xsl:template>

  <!-- what can stand directly in <lexicon> -->
  <xsl:template match="entry" mode="lw-top">
    <div class="lw-entry">
      <xsl:apply-templates select="*[1]" mode="band">
        <xsl:with-param name="prefix" select="'.'"/>
        <xsl:with-param name="title" select="@id"/>
        <xsl:with-param name="head" select="true()"/>
      </xsl:apply-templates>
      <xsl:apply-templates select="*[position() &gt; 1]" mode="band"/>
    </div>
  </xsl:template>

  <!-- the Tamang dictionary's header line: .hdr text -->
  <xsl:template match="hdr" mode="lw-top">
    <div class="lw-entry">
      <xsl:apply-templates select="." mode="band">
        <xsl:with-param name="prefix" select="'.'"/>
        <xsl:with-param name="head" select="true()"/>
      </xsl:apply-templates>
    </div>
  </xsl:template>

  <xsl:template match="comment" mode="lw-top">
    <xsl:apply-templates select="." mode="band"/>
  </xsl:template>

  <xsl:template match="*" mode="lw-top"/>

  <!-- a band: its name (with prefix), then its content -->
  <xsl:template match="*" mode="band">
    <xsl:param name="prefix" select="''"/>
    <xsl:param name="title" select="''"/>
    <xsl:param name="head" select="false()"/>
    <div>
      <xsl:attribute name="class">
        <xsl:text>lw-band</xsl:text>
        <xsl:if test="$head"> lw-head</xsl:if>
      </xsl:attribute>
      <xsl:if test="$title != ''">
        <xsl:attribute name="title"><xsl:value-of select="$title"/></xsl:attribute>
      </xsl:if>
      <span class="lw-tag"><xsl:value-of select="concat($prefix, local-name())"/></span>
      <span class="lw-val"><xsl:apply-templates select="node()" mode="lw-text"/></span>
    </div>
  </xsl:template>

  <!-- a comment keeps its leading * (Lex2XML.pl stores it); one that does not
       start with * is an ordinary band called "comment" -->
  <xsl:template match="comment[starts-with(normalize-space(.), '*')]" mode="band">
    <div class="lw-band lw-comment">
      <span class="lw-val"><xsl:value-of select="."/></span>
    </div>
  </xsl:template>

  <!-- <mode level="N">: each of its bands starts with N -->
  <xsl:template match="mode" mode="band">
    <xsl:variable name="level" select="@level"/>
    <xsl:for-each select="*">
      <xsl:apply-templates select="." mode="band">
        <xsl:with-param name="prefix" select="$level"/>
      </xsl:apply-templates>
    </xsl:for-each>
  </xsl:template>

  <!-- <sub>: its first band starts with .. ; the rest follow as they are -->
  <xsl:template match="sub" mode="band">
    <xsl:apply-templates select="*[1]" mode="band">
      <xsl:with-param name="prefix" select="'..'"/>
    </xsl:apply-templates>
    <xsl:apply-templates select="*[position() &gt; 1]" mode="band"/>
  </xsl:template>

  <!-- the text of a band -->
  <xsl:template match="text()" mode="lw-text">
    <xsl:value-of select="."/>
  </xsl:template>

  <xsl:template match="xcr" mode="lw-text">
    <span class="lw-xcr">
      <xsl:if test="@n"><xsl:attribute name="title">xcr <xsl:value-of select="@n"/></xsl:attribute></xsl:if>
      <xsl:text> [[ </xsl:text>
      <xsl:apply-templates select="node()" mode="lw-text"/>
    </span>
  </xsl:template>

  <xsl:template match="tbr" mode="lw-text">
    <xsl:text>&lt;</xsl:text>
    <xsl:apply-templates select="node()" mode="lw-text"/>
    <xsl:text>&gt;</xsl:text>
  </xsl:template>

  <!-- any other markup inside a band (suffix, ...) is just its text -->
  <xsl:template match="*" mode="lw-text">
    <xsl:apply-templates select="node()" mode="lw-text"/>
  </xsl:template>

</xsl:stylesheet>
