<?xml version="1.0" encoding="utf-8"?>
<!--
  why2html.xsl
  REwww's Interactive pane: why a form has no parse (a <why>, from
  serialize.why_element), as the Failures tab says it (failure-why.xsl).
  part = 'form': the form, the segment where the parse stopped marked;
  part = 'explanation' (the default): what went wrong and what the segment
  could be, over the tree of the paths (which shows what was read).
-->
<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" version="1.0">
  <xsl:include href="failure-why.xsl"/>
  <xsl:output method="html" encoding="utf-8"/>
  <xsl:param name="part" select="'explanation'"/>

  <xsl:template match="/why">
    <xsl:choose>
      <xsl:when test="$part = 'form'"><xsl:apply-templates select="form" mode="why"/></xsl:when>
      <xsl:otherwise>
        <div class="fail-explanation">
          <div><xsl:apply-templates select="head/node()" mode="why"/></div>
          <xsl:call-template name="why-details">
            <xsl:with-param name="read" select="false()"/>
          </xsl:call-template>
        </div>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:template>
</xsl:stylesheet>
