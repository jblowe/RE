<?xml version="1.0" encoding="utf-8"?>
<!--
  sets-isolates-failures.xsl
  Shared templates for the Isolates and Failures sections of a cognate-sets
  XML document.  Included (xsl:include) by sets2html.xsl and sets2tabular.xsl
  so both panes render these sections identically.
-->
<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" version="1.0">

  <!-- diff marks for the Browse pane's "Compare local with an earlier commit";
       no effect on a file that has no diff annotations -->
  <xsl:include href="diff-common.xsl"/>

  <!-- why a failure has no parse, as RE says it (the <why> of its <rfx>) -->
  <xsl:include href="failure-why.xsl"/>

  <!--
    linkify-rcn: split a space-separated rcn string into individual
    <a class="rcn-link"> elements so each correspondence ID is clickable.
    Shared by sets2tabular.xsl and sets2html.xsl via xsl:include.
  -->

  <!--
    take-digits: helper — returns the leading run of ASCII digits from $text.
    Used by linkify-reason to extract the numeric part of a correspondence ID.
  -->
  <xsl:template name="take-digits">
    <xsl:param name="text"/>
    <xsl:variable name="ch" select="substring($text, 1, 1)"/>
    <xsl:if test="$ch &gt;= '0' and $ch &lt;= '9'">
      <xsl:value-of select="$ch"/>
      <xsl:call-template name="take-digits">
        <xsl:with-param name="text" select="substring($text, 2)"/>
      </xsl:call-template>
    </xsl:if>
  </xsl:template>

  <!--
    linkify-reason: scan a failure-reason string and wrap every cNNN
    correspondence ID as an <a class="rcn-link"> so it is clickable.

    Algorithm (XSLT 1.0, no regex):
      • If the string starts with c + digit → extract the ID, emit a link,
        recurse on the rest.
      • Else if the string contains ' c' (space + lowercase c):
          – If the character after 'c' is a digit → emit the text before the
            match verbatim, a space, the link for cNNN, then recurse on the tail.
          – Otherwise → emit the text-before + 'c' verbatim and recurse on the
            remainder (avoids false matches for words like 'context').
      • Otherwise → emit the text verbatim.
  -->
  <xsl:template name="linkify-reason">
    <xsl:param name="text"/>
    <xsl:variable name="ch0" select="substring($text, 1, 1)"/>
    <xsl:variable name="ch1" select="substring($text, 2, 1)"/>
    <xsl:choose>
      <!-- String starts with cNNN -->
      <xsl:when test="$ch0 = 'c' and $ch1 &gt;= '0' and $ch1 &lt;= '9'">
        <xsl:variable name="digits">
          <xsl:call-template name="take-digits">
            <xsl:with-param name="text" select="substring($text, 2)"/>
          </xsl:call-template>
        </xsl:variable>
        <xsl:variable name="corr-id" select="concat('c', $digits)"/>
        <a class="rcn-link" href="#" data-corr-id="{$corr-id}">
          <xsl:value-of select="$corr-id"/>
        </a>
        <xsl:call-template name="linkify-reason">
          <xsl:with-param name="text" select="substring($text, string-length($corr-id) + 1)"/>
        </xsl:call-template>
      </xsl:when>
      <!-- String contains ' c' somewhere -->
      <xsl:when test="contains($text, ' c')">
        <xsl:variable name="before"  select="substring-before($text, ' c')"/>
        <xsl:variable name="after-c" select="substring-after($text,  ' c')"/>
        <xsl:variable name="digit"   select="substring($after-c, 1, 1)"/>
        <xsl:choose>
          <!-- Character after 'c' is a digit → real correspondence ID -->
          <xsl:when test="$digit &gt;= '0' and $digit &lt;= '9'">
            <xsl:value-of select="$before"/>
            <xsl:text> </xsl:text>
            <xsl:variable name="digits">
              <xsl:call-template name="take-digits">
                <xsl:with-param name="text" select="$after-c"/>
              </xsl:call-template>
            </xsl:variable>
            <xsl:variable name="corr-id" select="concat('c', $digits)"/>
            <a class="rcn-link" href="#" data-corr-id="{$corr-id}">
              <xsl:value-of select="$corr-id"/>
            </a>
            <xsl:call-template name="linkify-reason">
              <xsl:with-param name="text" select="substring($after-c, string-length($digits) + 1)"/>
            </xsl:call-template>
          </xsl:when>
          <!-- Not a correspondence ID (e.g. 'context', 'canon') — emit verbatim -->
          <xsl:otherwise>
            <xsl:value-of select="$before"/>
            <xsl:text> c</xsl:text>
            <xsl:call-template name="linkify-reason">
              <xsl:with-param name="text" select="$after-c"/>
            </xsl:call-template>
          </xsl:otherwise>
        </xsl:choose>
      </xsl:when>
      <!-- No more IDs — emit remainder verbatim -->
      <xsl:otherwise>
        <xsl:value-of select="$text"/>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:template>

  <!--
    sets-stats-toolbar: renders the n-sets / isolates / failures button bar
    that appears at the top of every Sets view (both paragraph and tabular).
    Defined here so sets2html.xsl and sets2tabular.xsl share one copy.
    Buttons carry data-target (named anchor to scroll to) and data-count
    (bare integer) so JavaScript can wire up scrollIntoView without parsing
    text content, and extract counts for the Research panel header.
  -->
  <xsl:template name="sets-stats-toolbar">
    <xsl:param name="n-sets"/>
    <xsl:param name="n-isolates"/>
    <xsl:param name="n-failures"/>
    <xsl:param name="createdat"/>
    <div class="tab-toolbar">
      <button class="btn btn-sm btn-outline-secondary sets-nav-btn"
              data-target="sets-top" data-count="{$n-sets}"><xsl:value-of select="$n-sets"/><xsl:text> sets</xsl:text></button>
      <button class="btn btn-sm btn-outline-secondary sets-nav-btn"
              data-target="isolates" data-count="{$n-isolates}"><xsl:value-of select="$n-isolates"/><xsl:text> isolates</xsl:text></button>
      <button class="btn btn-sm btn-outline-secondary sets-nav-btn"
              data-target="failures" data-count="{$n-failures}"><xsl:value-of select="$n-failures"/><xsl:text> failures</xsl:text></button>
      <span class="text-muted" style="font-size:0.85em; margin-left:.5rem;">created at: <xsl:value-of select="$createdat"/></span>
    </div>
  </xsl:template>

  <xsl:template name="linkify-rcn">
    <xsl:param name="text"/>
    <xsl:variable name="t" select="normalize-space($text)"/>
    <xsl:choose>
      <xsl:when test="contains($t, ' ')">
        <xsl:variable name="token" select="substring-before($t, ' ')"/>
        <a class="rcn-link" href="#" data-corr-id="{$token}"><xsl:value-of select="$token"/></a>
        <xsl:text> </xsl:text>
        <xsl:call-template name="linkify-rcn">
          <xsl:with-param name="text" select="normalize-space(substring-after($t, ' '))"/>
        </xsl:call-template>
      </xsl:when>
      <xsl:when test="$t != ''">
        <a class="rcn-link" href="#" data-corr-id="{$t}"><xsl:value-of select="$t"/></a>
      </xsl:when>
    </xsl:choose>
  </xsl:template>

  <xsl:template match="isolates">
    <a name="isolates"/>
    <style>
      .iso-badge { display:inline-block; padding:1px 5px; border-radius:3px;
                   font-size:0.78em; margin:1px 2px; white-space:nowrap; }
      .iso-no-mel      { background:#fff3cd; color:#856404; }
      .iso-no-set      { background:#e2e3e5; color:#383d41; }
      .iso-in-set      { background:#cce5ff; color:#004085; }
      .iso-mel         { background:#d4edda; color:#155724; }
      .iso-excl        { background:#f8d7da; color:#721c24; }
      .iso-fail-reason { display:block; margin-bottom:2px; white-space:normal; }
    </style>
    <h5>Isolates
      <small class="text-muted" style="font-size:0.8em; font-weight:normal;">
        n = <xsl:value-of select="count(rfx[not(@diff = 'deleted')])"/>
      </small>
    </h5>
    <!-- mel-used: true unless the <isolates> element carries mel="no",
         which the serialiser sets when no MEL file was configured for the run.
         When false, "No matching MEL" badges are suppressed for every row. -->
    <xsl:variable name="mel-used" select="not(@mel = 'no')"/>
    <table class="table table-sm table-striped table-hover table-bordered sortable iso-fail-table">
      <thead>
        <tr>
          <th class="col-plg">lg</th>
          <th class="col-pfm">lx</th>
          <th class="col-gloss">gl</th>
          <th class="col-pfm">pfm</th>
          <th class="col-rcn">rcn</th>
          <th class="col-plg">id</th>
          <th class="col-reasons">Reasons</th>
        </tr>
      </thead>
      <tbody>
        <xsl:for-each select="rfx">
          <tr>
            <xsl:call-template name="rowclass"/>
            <td class="col-plg"><xsl:call-template name="dattrs"><xsl:with-param name="f" select="'lg'"/><xsl:with-param name="base" select="'col-plg'"/></xsl:call-template><xsl:call-template name="dmark"/><xsl:value-of select="lg"/></td>
            <td class="col-pfm">
              <xsl:call-template name="dattrs"><xsl:with-param name="f" select="'lx'"/><xsl:with-param name="base" select="'col-pfm'"/></xsl:call-template>
              <xsl:call-template name="dold"><xsl:with-param name="f" select="'lx'"/></xsl:call-template>
              <span class="lx-interactive-link"
                    data-lex="{@id}"
                    data-lang="{lg}"
                    data-reflex="{lx}"
                    data-gloss="{gl}"
                    title="Load in Interactive tab">
                <xsl:choose>
                  <xsl:when test="lxf">
                    <xsl:value-of select="lx"/>
                    <small style="color:#888;"> &#187; <xsl:value-of select="lxf"/></small>
                  </xsl:when>
                  <xsl:when test="lxq">
                    <xsl:value-of select="lx"/>
                    <small style="color:#888;"> &#8674; <xsl:value-of select="lxq"/></small>
                  </xsl:when>
                  <xsl:otherwise><xsl:value-of select="lx"/></xsl:otherwise>
                </xsl:choose>
              </span>
            </td>
            <td class="col-gloss"><xsl:call-template name="dattrs"><xsl:with-param name="f" select="'gl'"/><xsl:with-param name="base" select="'col-gloss'"/></xsl:call-template><xsl:call-template name="dold"><xsl:with-param name="f" select="'gl'"/></xsl:call-template><xsl:value-of select="gl"/></td>
            <!-- pfm: first reconstruction always visible; '+' toggle reveals extras.
                 Each extra line shows its pfm + rcn so the rcn column stays simple. -->
            <td class="col-pfm">
              <xsl:call-template name="dattrs"><xsl:with-param name="f" select="'pfm'"/><xsl:with-param name="base" select="'col-pfm'"/></xsl:call-template>
              <xsl:call-template name="dold"><xsl:with-param name="f" select="'pfm'"/></xsl:call-template>
              <xsl:choose>
                <xsl:when test="count(recon) > 1">
                  <xsl:variable name="eid" select="concat('iso-pfm-', generate-id(.))"/>
                  <button class="iso-more-btn collapsed"
                          data-bs-toggle="collapse"
                          data-bs-target="#{$eid}"
                          aria-expanded="false"
                          title="Show all reconstructions">+</button>
                  <xsl:value-of select="recon[1]/pfm"/>
                  <div class="collapse iso-more-pfms" id="{$eid}">
                    <xsl:for-each select="recon[position() > 1]">
                      <div class="iso-extra-pfm">
                        <xsl:value-of select="pfm"/>
                        <xsl:text> </xsl:text>
                        <small class="text-muted">[<xsl:call-template name="linkify-rcn">
                          <xsl:with-param name="text" select="rcn"/>
                        </xsl:call-template>]</small>
                      </div>
                    </xsl:for-each>
                  </div>
                </xsl:when>
                <xsl:otherwise>
                  <xsl:value-of select="recon[1]/pfm"/>
                </xsl:otherwise>
              </xsl:choose>
            </td>
            <!-- rcn: first reconstruction only; extras are shown inline when pfm expands -->
            <td class="col-rcn">
              <xsl:call-template name="dattrs"><xsl:with-param name="f" select="'rcn'"/><xsl:with-param name="base" select="'col-rcn'"/></xsl:call-template>
              <xsl:call-template name="dold"><xsl:with-param name="f" select="'rcn'"/></xsl:call-template>
              <xsl:call-template name="linkify-rcn">
                <xsl:with-param name="text" select="recon[1]/rcn"/>
              </xsl:call-template>
            </td>
            <td class="col-plg">
              <span class="rfx-interactive-link"
                    data-lex="{@id}"
                    data-lang="{lg}"
                    data-reflex="{lx}"
                    data-gloss="{gl}"
                    title="Load in Interactive tab">
                <xsl:value-of select="@id"/>
              </span>
            </td>
            <td class="col-reasons">
              <!-- No matching MEL — suppressed when MEL was not configured -->
              <xsl:if test="$mel-used and not(matched_mel)">
                <span class="iso-badge iso-no-mel">No matching MEL</span>
              </xsl:if>
              <!-- No matching set -->
              <xsl:if test="not(in_set)">
                <span class="iso-badge iso-no-set">No matching set</span>
              </xsl:if>
              <!-- Found in set(s): one badge per set, hover shows pfm/rcn/mel summary -->
              <xsl:for-each select="in_set">
                <span class="iso-badge iso-in-set"
                      title="{@pfm} [{@rcn}] {@melid}: {@mel}">Set&#160;<xsl:value-of select="@num"/></span>
              </xsl:for-each>
              <!-- Matched MEL(s): one badge per MEL, hover shows all glosses -->
              <xsl:for-each select="matched_mel">
                <span class="iso-badge iso-mel"
                      title="{@glosses}"><xsl:value-of select="@id"/>:&#160;<xsl:value-of select="substring-before(concat(@glosses, ','), ',')"/></span>
              </xsl:for-each>
              <!-- Excluded by semantics: in a real set AND matched a MEL, yet still isolated -->
              <xsl:if test="in_set and matched_mel">
                <span class="iso-badge iso-excl">Excluded by semantics</span>
              </xsl:if>
            </td>
          </tr>
        </xsl:for-each>
      </tbody>
    </table>
  </xsl:template>

  <xsl:template match="failures">
    <a name="failures"/>
    <h5>Failures
      <small class="text-muted" style="font-size:0.8em; font-weight:normal;">
        n = <xsl:value-of select="count(rfx[not(@diff = 'deleted')])"/>
      </small>
    </h5>
    <table class="table table-sm table-striped table-hover table-bordered sortable iso-fail-table">
      <thead>
        <tr>
          <th class="col-plg">lg</th>
          <th class="col-pfm">lx</th>
          <th class="col-gloss">gl</th>
          <th class="col-plg">id</th>
          <th class="col-reasons">Reasons</th>
        </tr>
      </thead>
      <tbody>
        <xsl:for-each select="rfx">
          <tr>
            <xsl:call-template name="rowclass"/>
            <td class="col-plg"><xsl:call-template name="dattrs"><xsl:with-param name="f" select="'lg'"/><xsl:with-param name="base" select="'col-plg'"/></xsl:call-template><xsl:call-template name="dmark"/><xsl:value-of select="lg"/></td>
            <td class="col-pfm">
              <xsl:call-template name="dattrs"><xsl:with-param name="f" select="'lx'"/><xsl:with-param name="base" select="'col-pfm'"/></xsl:call-template>
              <xsl:call-template name="dold"><xsl:with-param name="f" select="'lx'"/></xsl:call-template>
              <span class="lx-interactive-link"
                    data-lex="{@id}"
                    data-lang="{lg}"
                    data-reflex="{lx}"
                    data-gloss="{gl}"
                    title="Load in Interactive tab">
                <xsl:call-template name="parsed"><xsl:with-param name="tag" select="'lx'"/></xsl:call-template>
                <xsl:choose>
                  <xsl:when test="lxf">
                    <small style="color:#888;"> &#187; <xsl:call-template name="parsed"><xsl:with-param name="tag" select="'lxf'"/></xsl:call-template></small>
                  </xsl:when>
                  <xsl:when test="lxq">
                    <small style="color:#888;"> &#8674; <xsl:call-template name="parsed"><xsl:with-param name="tag" select="'lxq'"/></xsl:call-template></small>
                  </xsl:when>
                </xsl:choose>
              </span>
            </td>
            <td class="col-gloss"><xsl:call-template name="dattrs"><xsl:with-param name="f" select="'gl'"/><xsl:with-param name="base" select="'col-gloss'"/></xsl:call-template><xsl:call-template name="dold"><xsl:with-param name="f" select="'gl'"/></xsl:call-template><xsl:value-of select="gl"/></td>
            <td class="col-plg">
              <span class="rfx-interactive-link"
                    data-lex="{@id}"
                    data-lang="{lg}"
                    data-reflex="{lx}"
                    data-gloss="{gl}"
                    title="Load in Interactive tab">
                <xsl:value-of select="@id"/>
              </span>
            </td>
            <td class="col-reasons">
              <xsl:call-template name="dattrs"><xsl:with-param name="f" select="'reasons'"/><xsl:with-param name="base" select="'col-reasons'"/></xsl:call-template>
              <xsl:call-template name="dold"><xsl:with-param name="f" select="'reasons'"/></xsl:call-template>
              <xsl:choose>
                <!-- the one sentence of what went wrong; a click opens the rest
                     (in the cell: the table is sortable, so no row of its own) -->
                <xsl:when test="why">
                  <details class="fail-why">
                    <summary><xsl:apply-templates select="why/head/node()" mode="why"/></summary>
                    <xsl:for-each select="why"><xsl:call-template name="why-details"/></xsl:for-each>
                    <div class="fail-cap">Reasons</div>
                    <xsl:call-template name="reason-badges"/>
                  </details>
                </xsl:when>
                <xsl:otherwise><xsl:call-template name="reason-badges"/></xsl:otherwise>
              </xsl:choose>
            </td>
          </tr>
        </xsl:for-each>
      </tbody>
    </table>
  </xsl:template>

  <!-- the text of the <rfx>'s element $tag (lx, lxf or lxq), the segment
       where its parse stopped marked if it is the text parsed -->
  <xsl:template name="parsed">
    <xsl:param name="tag"/>
    <xsl:choose>
      <xsl:when test="why/form[@of = $tag]"><xsl:apply-templates select="why/form" mode="why"/></xsl:when>
      <xsl:otherwise><xsl:value-of select="*[name() = $tag]"/></xsl:otherwise>
    </xsl:choose>
  </xsl:template>

  <!-- the reasons of the <rfx> as RE lists them -->
  <xsl:template name="reason-badges">
    <xsl:for-each select="reasons/reason">
      <span>
        <!-- the reason's kind, as RE gives it (parse_failures.kind_name);
             a sets.xml written before RE gave it has none -->
        <xsl:attribute name="class"><xsl:text>iso-badge iso-fail-reason</xsl:text><xsl:if test="@kind"> fail-<xsl:value-of select="@kind"/></xsl:if></xsl:attribute>
        <xsl:value-of select="."/>
      </span>
    </xsl:for-each>
    <xsl:if test="not(reasons/reason)">
      <span class="text-muted" style="font-size:0.85em;">—</span>
    </xsl:if>
  </xsl:template>

</xsl:stylesheet>
