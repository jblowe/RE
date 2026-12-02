<?xml version="1.0" encoding="utf-8"?>
<!--
  lexentry2html.xsl
  One or more lexicon records as a compact card, for the hover that shows the
  lexical record behind a form (static/asset/js/lexhover.js). The input is
  built by routes.api_lexicon_entry:

    <lexicon>
      <entry lg="tuk" id="tuk.1066"> ...the entry exactly as in the lexicon file... </entry>
      <missing id="tuk.9999"/>
    </lexicon>

  Every field of the record is shown, in file order, so whatever a project's
  lexicon carries (Sno, Notes, ...) appears without being listed here.
-->
<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" version="1.0">
  <xsl:output method="html" indent="no" encoding="utf-8"/>

  <!-- fields written as their text then their xcr after "[[", sub-entries as records -->
  <xsl:include href="lex-common.xsl"/>

  <xsl:template match="/lexicon">
    <div class="lex-recs">
      <xsl:apply-templates select="entry | missing"/>
    </div>
  </xsl:template>

  <xsl:template match="missing">
    <div class="lex-rec lex-missing">No lexicon record <xsl:value-of select="@id"/></div>
  </xsl:template>

  <xsl:template match="entry">
    <div class="lex-rec">
      <div class="lex-head">
        <span class="lex-lg"><xsl:value-of select="@lg"/></span>
        <xsl:text> </xsl:text>
        <b class="lex-hw"><xsl:for-each select="hw/text()"><xsl:value-of select="."/></xsl:for-each></b>
        <xsl:text> </xsl:text>
        <span class="lex-id"><xsl:value-of select="@id"/></span>
      </div>
      <dl class="lex-fields">
        <xsl:apply-templates select="hw/xcr"/>
        <xsl:apply-templates select="*[not(self::hw)]"/>
      </dl>
    </div>
  </xsl:template>

  <xsl:template match="hw/xcr">
    <dt>xcr <xsl:value-of select="@n"/></dt>
    <dd><xsl:value-of select="."/></dd>
  </xsl:template>

  <xsl:template match="*">
    <dt>
      <xsl:value-of select="local-name()"/>
      <xsl:if test="@xml:lang"><small> (<xsl:value-of select="@xml:lang"/>)</small></xsl:if>
    </dt>
    <dd><xsl:call-template name="field-value"/></dd>
  </xsl:template>
</xsl:stylesheet>
