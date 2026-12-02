<?xml version="1.0" encoding="utf-8"?>
<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" version="1.0">

    <xsl:output method="html" indent="yes" encoding="utf-8"/>
    <xsl:strip-space elements="*"/>

    <!-- ── Root ─────────────────────────────────────────────────────────── -->

    <xsl:template match="/">
        <div>
            <xsl:apply-templates select="slot_analysis"/>
        </div>
    </xsl:template>

    <xsl:template match="slot_analysis">
        <h5>Slot Analysis
          <small class="text-muted" style="font-size:0.8em; font-weight:normal;">
            &#160; project: <xsl:value-of select="@project"/>
            &#160; ToC: <xsl:value-of select="@toc"/>
            <xsl:if test="@fuzzy != ''">
                &#160; fuzzy: <xsl:value-of select="@fuzzy"/>
            </xsl:if>
            &#160; generated: <xsl:value-of select="@date"/>
          </small>
        </h5>

        <xsl:apply-templates select="language"/>
    </xsl:template>

    <!-- ── Per-language section ──────────────────────────────────────────── -->

    <xsl:template match="language">
        <div style="margin-top:2em">
          <h6 style="font-weight:600; margin-bottom:0.4em">
            <xsl:value-of select="@id"/>
            <small class="text-muted" style="font-size:0.85em; font-weight:normal; margin-left:1em">
              <xsl:value-of select="@total"/> forms&#160;&#160;
              <xsl:value-of select="@parsed"/> parsed&#160;&#160;
              <xsl:if test="number(@fallback) > 0">
                <xsl:value-of select="@fallback"/> fallback&#160;&#160;
              </xsl:if>
              <xsl:value-of select="@no_parse"/> no-parse
            </small>
          </h6>

          <!-- Character inventory -->
          <xsl:apply-templates select="characters"/>

          <xsl:choose>
            <xsl:when test="number(@parsed) = 0 and number(@fallback) = 0">
              <p class="text-muted" style="font-style:italic; margin-left:1em">No parsed forms.</p>
            </xsl:when>
            <xsl:otherwise>
              <!-- Slot / phoneme table -->
              <xsl:apply-templates select="slots"/>
              <!-- Syllable types -->
              <xsl:apply-templates select="syllable_types"/>
            </xsl:otherwise>
          </xsl:choose>

          <!-- No-parse list -->
          <xsl:apply-templates select="no_parses"/>
        </div>
    </xsl:template>

    <!-- ── Slot / phoneme table ───────────────────────────────────────────── -->

    <xsl:template match="slots">
        <table class="table table-sm table-bordered"
               style="width:auto; max-width:100%; margin-bottom:0.5em">
          <thead class="table-light">
            <tr>
              <th style="width:3em">Slot</th>
              <th>Phonemes (count)</th>
            </tr>
          </thead>
          <tbody>
            <xsl:apply-templates select="slot"/>
          </tbody>
        </table>
    </xsl:template>

    <xsl:template match="slot">
        <tr>
          <td style="font-weight:600; white-space:nowrap; vertical-align:top">
            <xsl:value-of select="@id"/>
          </td>
          <td style="overflow-wrap:break-word; word-break:break-word">
            <xsl:for-each select="phoneme">
              <span style="white-space:nowrap">
                <xsl:value-of select="@text"/>
                <sub class="cov-uses" style="margin-left:1px">
                  &#160;<xsl:value-of select="@count"/>
                </sub>
              </span>
              <xsl:if test="position() != last()">&#160;&#160; </xsl:if>
            </xsl:for-each>
          </td>
        </tr>
    </xsl:template>

    <!-- ── Character inventory ───────────────────────────────────────────── -->

    <xsl:template match="characters">
        <xsl:if test="char">
          <table class="table table-sm table-bordered"
                 style="width:auto; max-width:100%; margin-bottom:0.5em">
            <thead class="table-light">
              <tr><th>Character frequencies (as NFC)</th></tr>
            </thead>
            <tbody>
              <tr>
                <td style="line-height:2.2em; overflow-wrap:break-word; word-break:break-word">
                  <xsl:for-each select="char">
                    <span style="white-space:nowrap; margin-right:0.6em">
                      <xsl:attribute name="title">
                        <xsl:value-of select="@cp"/>
                        <xsl:text> </xsl:text>
                        <xsl:value-of select="@name"/>
                      </xsl:attribute>
                      <xsl:choose>
                        <xsl:when test="@known = 'false'">
                          <b style="color:red">
                            <xsl:if test="@combining = 'true'">&#x25CC;</xsl:if>
                            <xsl:value-of select="@text"/>
                          </b>
                        </xsl:when>
                        <xsl:otherwise>
                          <xsl:if test="@combining = 'true'">&#x25CC;</xsl:if>
                          <xsl:value-of select="@text"/>
                        </xsl:otherwise>
                      </xsl:choose>
                      <sub style="color:#888; font-size:0.75em">&#8201;<xsl:value-of select="@count"/></sub>
                    </span>
                  </xsl:for-each>
                </td>
              </tr>
            </tbody>
          </table>
        </xsl:if>
    </xsl:template>

    <!-- ── Syllable types table ───────────────────────────────────────────── -->

    <xsl:template match="syllable_types">
        <xsl:if test="type">
          <details style="margin-top:0.5em; margin-bottom:0.5em">
            <summary class="text-muted" style="font-size:0.9em; cursor:pointer">
              Syllable types (<xsl:value-of select="count(type)"/>)
            </summary>
            <table class="table table-sm table-striped"
                   style="width:auto; max-width:40em; margin-top:0.4em">
              <thead class="table-light">
                <tr>
                  <th>Pattern</th>
                  <th style="text-align:right">Forms</th>
                </tr>
              </thead>
              <tbody>
                <xsl:for-each select="type">
                  <tr>
                    <td style="font-family:monospace"><xsl:value-of select="@pattern"/></td>
                    <td style="text-align:right"><xsl:value-of select="@count"/></td>
                  </tr>
                </xsl:for-each>
              </tbody>
            </table>
          </details>
        </xsl:if>
    </xsl:template>

    <!-- ── No-parse list ──────────────────────────────────────────────────── -->

    <xsl:template match="no_parses">
        <xsl:if test="form">
          <details style="margin-top:0.5em">
            <summary class="text-muted" style="font-size:0.9em; cursor:pointer">
              No parse (<xsl:value-of select="count(form)"/>)
            </summary>
            <table class="table table-sm table-striped"
                   style="width:auto; max-width:65em; margin-top:0.4em">
              <thead class="table-light">
                <tr>
                  <th>Form</th>
                  <th>Gloss</th>
                  <th>Notes</th>
                  <xsl:if test="form[@context]">
                    <th>Full form</th>
                  </xsl:if>
                </tr>
              </thead>
              <tbody>
                <xsl:for-each select="form">
                  <tr>
                    <td>
                      <xsl:choose>
                        <xsl:when test="span">
                          <xsl:for-each select="span">
                            <xsl:choose>
                              <xsl:when test="@unknown = 'true'">
                                <b style="color:red"><xsl:value-of select="@text"/></b>
                              </xsl:when>
                              <xsl:otherwise>
                                <xsl:value-of select="@text"/>
                              </xsl:otherwise>
                            </xsl:choose>
                          </xsl:for-each>
                        </xsl:when>
                        <xsl:otherwise>
                          <xsl:value-of select="@orig"/>
                        </xsl:otherwise>
                      </xsl:choose>
                    </td>
                    <td class="text-muted"><xsl:value-of select="@gloss"/></td>
                    <td class="text-muted" style="font-size:0.85em; white-space:nowrap">
                      <xsl:if test="@label != ''">
                        <span style="font-style:italic"><xsl:value-of select="@label"/></span>
                        <xsl:if test="@pattern">&#160;·&#160;</xsl:if>
                      </xsl:if>
                      <xsl:if test="@pattern">
                        <code style="font-size:0.95em"><xsl:value-of select="@pattern"/></code>
                      </xsl:if>
                    </td>
                    <xsl:if test="../form[@context]">
                      <td class="text-muted" style="font-size:0.9em">
                        <xsl:value-of select="@context"/>
                      </td>
                    </xsl:if>
                  </tr>
                </xsl:for-each>
              </tbody>
            </table>
          </details>
        </xsl:if>
    </xsl:template>

</xsl:stylesheet>
