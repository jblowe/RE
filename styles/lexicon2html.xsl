<?xml version="1.0" encoding="utf-8"?>
<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" version="1.0">

    <xsl:output
            method="html"
            indent="yes"
            encoding="utf-8"/>

    <!-- a headword with its cross-references (xcr) -->
    <xsl:include href="lex-common.xsl"/>

    <xsl:template match="/">
        <div>
            <div style="float: left; width:60px;">
                <b>n =
                    <xsl:value-of select="count(lexicon/entry)"/>
                </b>
            </div>
            <div style="float: left; width:300px;">
                <i>created at:
                    <xsl:value-of select=".//createdat"/>
                </i>
            </div>
            <div style="clear:both;"></div>
            <xsl:apply-templates select=".//lexicon"/>
        </div>
    </xsl:template>

    <xsl:template match="lexicon">
        <div>
            <div class="table-responsive">
            <table class="table table-sm table-striped table-bordered sortable">
                <thead/>
                <xsl:for-each select="entry">
                    <tr class="table-secondary">
                        <th>
                        <xsl:apply-templates select="@id"/>
                        </th>
                        <th>
                        <b><xsl:call-template name="hw-headword"><xsl:with-param name="hw" select="hw"/></xsl:call-template></b>
                        <xsl:call-template name="hw-xcrs"><xsl:with-param name="hw" select="hw"/></xsl:call-template>
                        </th>
                        <th>
                            <xsl:for-each select="ngl">
                                <i><xsl:value-of select="." /></i>
                                <xsl:if test="position() != last()">, </xsl:if>
                            </xsl:for-each>
                        </th>
                    </tr>
                    <xsl:apply-templates/>
                </xsl:for-each>
            </table>
            </div>
        </div>
    </xsl:template>

    <xsl:template match="hw">
        <tr>
            <td>hw</td>
            <td colspan="2"><xsl:call-template name="hw-inline"/></td>
        </tr>
    </xsl:template>

    <xsl:template match="*">
        <tr>
            <td>
                <xsl:value-of select="name(.)" />
            </td>
            <td colspan="2">
                <xsl:call-template name="field-value"/>
            </td>
        </tr>
    </xsl:template>

</xsl:stylesheet>
