<?xml version="1.0" encoding="utf-8"?>
<!--
  failure-why.xsl
  Why a form has no parse, as RE says it (explain_failures, which REgtk's
  Failed Parses popover says too), from the <why> serialize.why_element
  writes into a failure's <rfx>:
    <form before seg rest [reached] [of]/>  the text parsed, split where the
               parse stopped; of: the element of the <rfx> it is, unless
               rules changed the form
    <head>     the one sentence of what went wrong
    <strip>, <caption>, <item>, <read>   the details
  Their text is mixed with <seg> (the segment), <row> (a row of the table)
  and <tt> (letters of the table's own).
  Included by sets-isolates-failures.xsl (the Failures tab) and
  why2html.xsl (REwww's Interactive pane).
-->
<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" version="1.0">

  <!-- the segment where the parse stopped (a caret if it is a place) -->
  <xsl:template name="why-seg">
    <xsl:param name="text"/>
    <span class="fail-seg">
      <xsl:choose>
        <xsl:when test="string($text)"><xsl:value-of select="$text"/></xsl:when>
        <xsl:otherwise>&#8248;</xsl:otherwise>
      </xsl:choose>
    </span>
  </xsl:template>

  <!-- the form as parsed, the segment red, what the parse did not reach dim -->
  <xsl:template match="form" mode="why">
    <xsl:value-of select="@before"/>
    <xsl:call-template name="why-seg"><xsl:with-param name="text" select="@seg"/></xsl:call-template>
    <xsl:choose>
      <xsl:when test="@reached = 'yes'"><xsl:value-of select="@rest"/></xsl:when>
      <xsl:when test="string(@rest)"><span class="fail-rest"><xsl:value-of select="@rest"/></span></xsl:when>
    </xsl:choose>
  </xsl:template>

  <xsl:template match="seg" mode="why">
    <xsl:call-template name="why-seg"><xsl:with-param name="text" select="."/></xsl:call-template>
  </xsl:template>
  <xsl:template match="row" mode="why">
    <a class="rcn-link" href="#" data-corr-id="{@id}"><xsl:value-of select="."/></a>
  </xsl:template>
  <xsl:template match="tt" mode="why"><code><xsl:value-of select="."/></code></xsl:template>
  <xsl:template match="text()" mode="why"><xsl:value-of select="."/></xsl:template>

  <!-- the details of the <why> in context: the syllables, what the segment
       could be and why each may not be it, and (if read) what was read -->
  <xsl:template name="why-details">
    <xsl:param name="read" select="true()"/>
    <xsl:if test="form and not(form/@of)">
      <div class="fail-cap">Parsed as <xsl:apply-templates select="form" mode="why"/>, after the rules</div>
    </xsl:if>
    <xsl:if test="strip">
      <div class="fail-cap">Its syllables</div>
      <table class="fail-strip">
        <tr>
          <xsl:for-each select="strip/syl">
            <td>
              <xsl:choose>
                <xsl:when test="position() = last()">
                  <xsl:call-template name="why-seg"><xsl:with-param name="text" select="."/></xsl:call-template>
                </xsl:when>
                <xsl:otherwise><xsl:value-of select="."/></xsl:otherwise>
              </xsl:choose>
            </td>
          </xsl:for-each>
        </tr>
        <tr class="fail-slots">
          <xsl:for-each select="strip/syl">
            <td>
              <xsl:if test="position() = last()"><xsl:attribute name="class">fail-seg-slot</xsl:attribute></xsl:if>
              <xsl:value-of select="@slot"/>
            </td>
          </xsl:for-each>
        </tr>
      </table>
    </xsl:if>
    <xsl:if test="item">
      <div class="fail-cap"><xsl:apply-templates select="caption/node()" mode="why"/></div>
      <div class="fail-items">
        <xsl:for-each select="item">
          <div><xsl:apply-templates select="what/node()" mode="why"/></div>
          <div><xsl:apply-templates select="says/node()" mode="why"/></div>
        </xsl:for-each>
      </div>
    </xsl:if>
    <xsl:if test="$read and read">
      <div class="fail-cap">Read so far</div>
      <xsl:for-each select="read/chip">
        <span class="fail-chip">
          <xsl:value-of select="."/>
          <xsl:if test="string(@ids)">
            <xsl:text> </xsl:text><small><xsl:value-of select="@ids"/></small>
          </xsl:if>
        </span>
      </xsl:for-each>
    </xsl:if>
  </xsl:template>

</xsl:stylesheet>
