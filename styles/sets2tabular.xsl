<?xml version="1.0" encoding="utf-8"?>
<xsl:stylesheet version="1.0"
                xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
                xmlns:exsl="http://xmlns.opentechnology.org/xslt-extensions/functions"
                xmlns:re="http://exslt.org/re"
>

  <xsl:include href="sets-isolates-failures.xsl"/>

  <xsl:output
          method="html"
          indent="yes"
          encoding="utf-8"/>

  <!-- When lazy='1' the isolates and failures sections are replaced with
       lightweight stubs; the client fetches them on demand. -->
  <xsl:param name="lazy" select="'0'"/>

  <xsl:template match="/">
    <div>
      <div class="row">
        <div class="col">
          <h5>Regular cognate sets</h5>
          <xsl:call-template name="sets-stats-toolbar">
            <xsl:with-param name="n-sets"     select="count(.//sets/set[not(@diff = 'deleted')])"/>
            <xsl:with-param name="n-isolates" select="count(.//isolates/rfx[not(@diff = 'deleted')])"/>
            <xsl:with-param name="n-failures" select="count(.//failures/rfx[not(@diff = 'deleted')])"/>
            <xsl:with-param name="createdat"  select=".//createdat"/>
          </xsl:call-template>
        </div>
      </div>
      <div class="row">
        <div class="col">
          <a name="sets-top"/>
          <div class="re-scroll-table">
            <table class="table table-sm table-hover table-bordered sets sortable">
              <thead>
                <tr>
                  <th class="col-num">num</th>
                  <th class="col-plg">plg</th>
                  <th class="col-pfm">pfm</th>
                  <th class="col-rcn">rcn</th>
                  <th class="col-mel">mel</th>
                  <xsl:apply-templates select=".//languages"/>
                </tr>
              </thead>
              <xsl:call-template name="sets">
                <xsl:with-param name="lgs" select=".//languages"/>
              </xsl:call-template>
            </table>
          </div>
        </div>
      </div>
      <xsl:choose>
        <xsl:when test="$lazy = '1'">
          <div class="row"><div class="col">
            <a name="isolates"/>
            <div class="iso-fail-stub" data-section="isolates">
              <button class="btn btn-sm btn-outline-secondary iso-fail-load-btn mt-2">
                <xsl:text>Load </xsl:text><xsl:value-of select="count(.//isolates/rfx)"/><xsl:text> isolates</xsl:text>
              </button>
            </div>
          </div></div>
          <div class="row"><div class="col">
            <a name="failures"/>
            <div class="iso-fail-stub" data-section="failures">
              <button class="btn btn-sm btn-outline-secondary iso-fail-load-btn mt-2">
                <xsl:text>Load </xsl:text><xsl:value-of select="count(.//failures/rfx)"/><xsl:text> failures</xsl:text>
              </button>
            </div>
          </div></div>
        </xsl:when>
        <xsl:otherwise>
          <div class="row">
            <div class="col">
              <xsl:apply-templates select=".//isolates"/>
            </div>
          </div>
          <div class="row">
            <div class="col">
              <xsl:apply-templates select=".//failures"/>
            </div>
          </div>
        </xsl:otherwise>
      </xsl:choose>
    </div>
  </xsl:template>

  <xsl:template name="sets">
    <xsl:param name="lgs"/>
    <xsl:for-each select=".//sets/set">
      <tr>
        <xsl:call-template name="rowclass"/>
        <td class="col-num">
          <xsl:call-template name="dmark"/>
          <span class="set-interactive-link" data-set-num="{id}" title="Load in Interactive tab">
            <xsl:value-of select="id"/>
          </span>
        </td>

        <xsl:choose>
          <xsl:when test="multi">
            <td class="col-plg">
              <xsl:value-of select="multi[1]/plg"/>
            </td>
            <td class="col-pfm">
              <xsl:call-template name="dattrs"><xsl:with-param name="f" select="'pfm'"/><xsl:with-param name="base" select="'col-pfm'"/></xsl:call-template>
              <xsl:call-template name="dold"><xsl:with-param name="f" select="'pfm'"/></xsl:call-template>
              <xsl:if test="count(multi) &gt; 1">
                <button type="button" class="cov-hm-toggle"
                        data-bs-toggle="collapse"
                        data-bs-target="{concat('#set-multi-', generate-id(.))}"
                        data-more-count="{count(multi) - 1}"
                        aria-expanded="false"
                        title="Show all reconstructions">+<xsl:value-of select="count(multi) - 1"/></button>
              </xsl:if>
              <xsl:value-of select="multi[1]/pfm"/>
              <xsl:call-template name="sup-note"><xsl:with-param name="sup" select="multi[1]/sup"/></xsl:call-template>
              <xsl:if test="count(multi) &gt; 1">
                <div class="collapse iso-more-pfms" id="{concat('set-multi-', generate-id(.))}">
                  <xsl:for-each select="multi[position() &gt; 1]">
                    <div class="iso-extra-pfm">
                      <xsl:value-of select="pfm"/>
                      <xsl:text> </xsl:text>
                      <small class="text-muted">[<xsl:call-template name="linkify-rcn">
                        <xsl:with-param name="text" select="rcn"/>
                      </xsl:call-template>]</small>
                      <xsl:call-template name="sup-note"><xsl:with-param name="sup" select="sup"/></xsl:call-template>
                    </div>
                  </xsl:for-each>
                </div>
              </xsl:if>
            </td>
            <td class="col-rcn">
              <xsl:call-template name="dattrs"><xsl:with-param name="f" select="'rcn'"/><xsl:with-param name="base" select="'col-rcn'"/></xsl:call-template>
              <xsl:call-template name="dold"><xsl:with-param name="f" select="'rcn'"/></xsl:call-template>
              <xsl:call-template name="linkify-rcn">
                <xsl:with-param name="text" select="multi[1]/rcn"/>
              </xsl:call-template>
            </td>
          </xsl:when>
          <xsl:otherwise>
            <td class="col-plg">
              <xsl:value-of select="plg"/>
            </td>
            <td class="col-pfm">
              <xsl:call-template name="dattrs"><xsl:with-param name="f" select="'pfm'"/><xsl:with-param name="base" select="'col-pfm'"/></xsl:call-template>
              <xsl:call-template name="dold"><xsl:with-param name="f" select="'pfm'"/></xsl:call-template>
              <xsl:value-of select="pfm"/>
            </td>
            <td class="col-rcn">
              <xsl:call-template name="dattrs"><xsl:with-param name="f" select="'rcn'"/><xsl:with-param name="base" select="'col-rcn'"/></xsl:call-template>
              <xsl:call-template name="dold"><xsl:with-param name="f" select="'rcn'"/></xsl:call-template>
              <xsl:call-template name="linkify-rcn">
                <xsl:with-param name="text" select="rcn"/>
              </xsl:call-template>
            </td>
          </xsl:otherwise>
        </xsl:choose>
        <td class="col-mel" title="{mel}">
          <xsl:value-of select="melid"/>:
          <xsl:value-of select="substring-before(concat(mel, ',' ) , ',')"/>
          <xsl:if test="merged">
            <xsl:text> </xsl:text>
            <span class="set-merged" title="Made by merging overlapping sets (merge {merged/@id}); the MELs of the sets merged: {merged/from/@melid}">merged</span>
          </xsl:if>
        </td>
        <xsl:variable name="reflexes" select="sf"/>
        <xsl:for-each select="$lgs/*">
          <xsl:variable name="label" select="."/>
          <td class="col-lg" style="vertical-align:top">
            <!-- Leaf language reflexes: search at any depth -->
            <xsl:for-each select="$reflexes//rfx">
              <xsl:if test="lg = $label">
                <!-- Each form gets its own line; gloss shown inline so that
                     multiple tone/semantic variants in one cell stay legible.
                     class rfx-gloss is toggled by the "Show/Hide glosses"
                     button via #sets-content.glosses-hidden .rfx-gloss. -->
                <div data-lex="{id}">
                  <xsl:call-template name="dattrs"/>
                  <xsl:call-template name="dold"/>
                  <xsl:choose>
                    <xsl:when test="lxf">
                      <xsl:value-of select="lx"/>
                      <small style="color:#888;"> &#187; <xsl:value-of select="lxf"/></small>
                    </xsl:when>
                    <xsl:when test="lxq">
                      <xsl:value-of select="lx"/>
                      <small style="color:#888;"> &#8674; <xsl:value-of select="lxq"/></small>
                    </xsl:when>
                    <xsl:otherwise>
                      <xsl:apply-templates select="lx"/>
                    </xsl:otherwise>
                  </xsl:choose>
                  <xsl:if test="gl != ''">
                    <xsl:text> </xsl:text>
                    <small class="rfx-gloss" style="color:#888"><xsl:value-of select="gl"/></small>
                  </xsl:if>
                </div>
              </xsl:if>
            </xsl:for-each>
            <!-- Intermediate proto-language reconstructions: match subset by plg -->
            <xsl:for-each select="$reflexes//subset">
              <xsl:if test="plg = $label">
                <div title="{id}">
                  <xsl:value-of select="pfm"/>
                  <xsl:if test="rcn != ''">
                    <xsl:text> </xsl:text>
                    <small class="rfx-gloss" style="color:#888"><xsl:value-of select="rcn"/></small>
                  </xsl:if>
                </div>
              </xsl:if>
            </xsl:for-each>
          </td>
        </xsl:for-each>
      </tr>
    </xsl:for-each>
  </xsl:template>


  <xsl:template match="multi">
    <td>
      <div class="plg">
        <xsl:value-of select="plg"/>
      </div>
      <div class="pfm">
        <xsl:value-of select="pfm"/>
      </div>
      <div class="pgl">
        <xsl:value-of select="pgl"/>
      </div>
      <div class="rcn">[<xsl:call-template name="linkify-rcn"><xsl:with-param name="text" select="rcn"/></xsl:call-template>]
      </div>
    </td>
  </xsl:template>


  <xsl:template match="languages">
    <xsl:for-each select="*">
      <th class="col-lg">
        <xsl:call-template name="dattrs"><xsl:with-param name="base" select="'col-lg'"/></xsl:call-template>
        <xsl:value-of select="."/>
      </th>
    </xsl:for-each>
  </xsl:template>

  <xsl:template match="set" name="set">
    <li class="sf">
      <div class="wrapper etymonrow">
        <div class="id">
          <xsl:value-of select="id"/>
        </div>
        <div class="plg">
          <xsl:value-of select="plg"/>
        </div>
        <div class="pfm">
          <xsl:value-of select="pfm"/>
        </div>
        <div class="pgl">
          <xsl:value-of select="pgl"/>
        </div>
        <div class="rcn">[<xsl:value-of select="rcn"/>]
        </div>
        <div class="mel" title="{mel}"><xsl:value-of select="melid"/>:
          <xsl:value-of select="substring-before(concat(mel, ',' ) , ',')"/>
        </div>
      </div>
      <xsl:apply-templates select="sf"/>
    </li>
  </xsl:template>

  <xsl:template match="sf">
    <xsl:apply-templates select="rfx"/>
    <xsl:apply-templates select="subset"/>
  </xsl:template>

  <xsl:template match="subset">
    <div class="level{@level}">
      <li>
        <div class="wrapper subsetrow">
          <div class="id">
            <xsl:value-of select="id"/>
          </div>
          <div class="plg">
            <xsl:value-of select="plg"/>
          </div>
          <div class="pfm">
            <xsl:value-of select="pfm"/>
          </div>
          <div class="pgl">
            <xsl:value-of select="pgl"/>
          </div>
          <div class="rcn">[<xsl:value-of select="rcn"/>]
          </div>
        </div>
      </li>
      <ul class="list-unstyled">
        <xsl:apply-templates select="sf2"/>
      </ul>
    </div>
  </xsl:template>

  <xsl:template match="rfx">
    <li>
      <div class="wrapper">
        <div class="lg">
          <xsl:apply-templates select="lg"/>
        </div>
        <div class="lx">
          <xsl:choose>
            <xsl:when test="lxf">
              <xsl:apply-templates select="lx"/>
              <small style="color:#888;"> &#187; <xsl:value-of select="lxf"/></small>
            </xsl:when>
            <xsl:when test="lxq">
              <xsl:apply-templates select="lx"/>
              <small style="color:#888;"> &#8674; <xsl:apply-templates select="lxq"/></small>
            </xsl:when>
            <xsl:otherwise>
              <xsl:apply-templates select="lx"/>
            </xsl:otherwise>
          </xsl:choose>
        </div>
        <div class="gl">
          <xsl:apply-templates select="gl"/>
        </div>
        <xsl:choose>
          <xsl:when test="hn">
            <div class="nn">[<xsl:apply-templates select="hn"/>]
            </div>
          </xsl:when>
          <xsl:when test="id">
            <div class="nn">[<xsl:apply-templates select="id"/>]
            </div>
          </xsl:when>
          <xsl:otherwise/>
        </xsl:choose>
      </div>
    </li>
  </xsl:template>

  <!-- In a merged set: the reflexes a reconstruction derives (the others
       belong to the set's other reconstructions). -->
  <xsl:template name="sup-note">
    <xsl:param name="sup"/>
    <xsl:if test="$sup/ref">
      <small class="text-muted set-sup" title="The reflexes this reconstruction derives">
        <xsl:text> → </xsl:text>
        <xsl:for-each select="$sup/ref">
          <xsl:if test="position() &gt; 1"><xsl:text>, </xsl:text></xsl:if>
          <xsl:value-of select="@lg"/><xsl:text> </xsl:text><xsl:value-of select="@lx"/>
        </xsl:for-each>
      </small>
    </xsl:if>
  </xsl:template>

  <xsl:template match="gl|hw|lx">
    <xsl:apply-templates/>
  </xsl:template>

</xsl:stylesheet>
