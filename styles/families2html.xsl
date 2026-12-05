<?xml version="1.0" encoding="utf-8"?>
<!-- The families above the word of a run (stems, roots: the <families>
     section of its sets XML, as morphology.families_element writes it), one
     level at a time: each family with its key, meaning and counts, the
     families of the level below it holds (a root that is all of one stem
     shows that stem's sets as its own), its sets by their ids in <sets>
     with the reflexes there, and the reflexes it joins that are in no set.
     A set's other analyses fold behind "… n more".

     The toolbar (a button for each level, the search, "Hide … with only
     one …", Counts) is only markup here: REwww's families.js does the
     searching and hiding on the page, and fetches a level when chosen.

     level: the level shown, by name; any other, or none, the coarsest.
     browse: '1' for REwww's Browse tab, which offers the levels as views of
     the file itself and is not the run loaded: no level buttons, and set ids
     that are not links to the Sets tab. -->
<xsl:stylesheet version="1.0"
                xmlns:xsl="http://www.w3.org/1999/XSL/Transform">

  <xsl:output method="html" indent="no" encoding="utf-8"/>

  <xsl:param name="level" select="''"/>
  <xsl:param name="browse" select="''"/>

  <xsl:key name="set" match="sets/set" use="id"/>
  <xsl:key name="family" match="family" use="@id"/>

  <xsl:variable name="levels" select="/*/families/level"/>
  <xsl:variable name="shown"
                select="$levels[@name = $level] | $levels[last()][not($levels[@name = $level])]"/>

  <xsl:template match="/">
    <xsl:choose>
      <xsl:when test="not($levels)">
        <p class="text-muted">This run has no families: its table of correspondences has no morphology.</p>
      </xsl:when>
      <xsl:otherwise>
        <div class="fam-view" data-level="{$shown/@name}">
          <xsl:call-template name="toolbar"/>
          <div class="fam-list">
            <xsl:apply-templates select="$shown/family[not(@compound)]" mode="top"/>
            <xsl:if test="not($shown/family[not(@compound)])">
              <p class="text-muted">No families at this level.</p>
            </xsl:if>
          </div>
        </div>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:template>

  <!-- ── the toolbar ──────────────────────────────────────────────────────── -->

  <xsl:template name="toolbar">
    <xsl:variable name="below">
      <xsl:choose>
        <xsl:when test="$shown/preceding-sibling::level">
          <xsl:value-of select="$shown/preceding-sibling::level[1]/@name"/>
        </xsl:when>
        <xsl:otherwise>set</xsl:otherwise>
      </xsl:choose>
    </xsl:variable>
    <div class="tab-toolbar fam-toolbar">
      <xsl:if test="$browse != '1'">
      <div class="btn-group btn-group-sm" role="group" aria-label="Level">
        <!-- the coarsest first, as the view nests the finer in it -->
        <xsl:for-each select="$levels">
          <xsl:sort select="position()" data-type="number" order="descending"/>
          <button type="button" data-fam-level="{@name}">
            <xsl:attribute name="class">
              <xsl:text>btn btn-outline-secondary</xsl:text>
              <xsl:if test="@name = $shown/@name"> active</xsl:if>
            </xsl:attribute>
            <xsl:call-template name="plural-title">
              <xsl:with-param name="name" select="@name"/>
            </xsl:call-template>
            <span class="fam-total"><xsl:value-of select="@families"/></span>
          </button>
        </xsl:for-each>
      </div>
      </xsl:if>
      <input type="search" class="form-control form-control-sm fam-search"
             placeholder="key, meaning, reflex or language"
             aria-label="Search the families"/>
      <label class="fam-check">
        <input type="checkbox" class="fam-hide-single"/>
        <xsl:text> Hide </xsl:text>
        <xsl:value-of select="concat($shown/@name, 's with only one ', $below)"/>
      </label>
      <label class="fam-check">
        <input type="checkbox" class="fam-counts-toggle" checked="checked"/>
        <xsl:text> Counts</xsl:text>
      </label>
      <span class="fam-shown text-muted"></span>
    </div>
  </xsl:template>

  <!-- Roots, Stems: a level's name capitalised, in the plural -->
  <xsl:template name="plural-title">
    <xsl:param name="name"/>
    <xsl:value-of select="translate(substring($name, 1, 1),
                                    'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ')"/>
    <xsl:value-of select="concat(substring($name, 2), 's ')"/>
  </xsl:template>

  <!-- ── a family ─────────────────────────────────────────────────────────── -->

  <xsl:template match="family" mode="top">
    <div class="fam" data-fam="{@id}">
      <xsl:if test="@single = 'yes'">
        <xsl:attribute name="data-single">yes</xsl:attribute>
      </xsl:if>
      <div class="fam-head">
        <span class="fam-key"><xsl:value-of select="@key"/></span>
        <xsl:apply-templates select="meaning"/>
        <xsl:call-template name="counts"/>
        <xsl:if test="also">
          <span class="fam-also">
            <xsl:text>also </xsl:text>
            <xsl:for-each select="also[position() &lt;= 3]">
              <xsl:if test="position() &gt; 1">, </xsl:if>
              <xsl:value-of select="."/>
            </xsl:for-each>
            <xsl:if test="count(also) &gt; 3">, …</xsl:if>
          </span>
        </xsl:if>
      </div>
      <div class="fam-body">
        <xsl:call-template name="body"/>
      </div>
    </div>
  </xsl:template>

  <xsl:template match="meaning">
    <xsl:choose>
      <xsl:when test="@differ = 'yes'">
        <span class="fam-meaning"><xsl:value-of select="."/></span>
        <span class="fam-differ">meanings differ</span>
      </xsl:when>
      <xsl:otherwise>
        <span class="fam-meaning">“<xsl:value-of select="."/>”</span>
      </xsl:otherwise>
    </xsl:choose>
  </xsl:template>

  <!-- 7 reflexes in 6 languages -->
  <xsl:template name="counts">
    <xsl:variable name="languages" select="normalize-space(@languages)"/>
    <xsl:variable name="n-languages"
                  select="string-length($languages) - string-length(translate($languages, ' ', '')) + 1"/>
    <span class="fam-counts" title="{$languages}">
      <xsl:value-of select="@reflexes"/>
      <xsl:choose>
        <xsl:when test="@reflexes = 1"> reflex in </xsl:when>
        <xsl:otherwise> reflexes in </xsl:otherwise>
      </xsl:choose>
      <xsl:value-of select="$n-languages"/>
      <xsl:choose>
        <xsl:when test="$n-languages = 1"> language</xsl:when>
        <xsl:otherwise> languages</xsl:otherwise>
      </xsl:choose>
    </span>
  </xsl:template>

  <!-- What a family holds: the families below it (one it is all of, flat),
       its sets, and its reflexes in none of them. -->
  <xsl:template name="body">
    <xsl:for-each select="member">
      <xsl:variable name="member" select="key('family', @ref)"/>
      <xsl:choose>
        <xsl:when test="@same = 'yes'">
          <xsl:for-each select="$member">
            <xsl:call-template name="body"/>
          </xsl:for-each>
        </xsl:when>
        <xsl:otherwise>
          <div class="fam-member" data-fam="{@ref}">
            <div class="fam-member-head">
              <span class="fam-member-key"><xsl:value-of select="@key"/></span>
              <xsl:if test="string($member/meaning)">
                <span class="fam-fn"><xsl:value-of select="$member/meaning"/></span>
              </xsl:if>
            </div>
            <div class="fam-body">
              <xsl:for-each select="$member">
                <xsl:call-template name="body"/>
              </xsl:for-each>
            </div>
          </div>
        </xsl:otherwise>
      </xsl:choose>
    </xsl:for-each>
    <xsl:apply-templates select="set"/>
    <xsl:apply-templates select="joined"/>
  </xsl:template>

  <!-- 812 *stop-a nom. sg. fem. · bcs stopa, cz stopa -->
  <xsl:template match="family/set">
    <div class="fam-set">
      <div class="fam-line">
        <xsl:choose>
          <xsl:when test="$browse = '1'">
            <span class="fam-set-id"><xsl:value-of select="@ref"/></span>
          </xsl:when>
          <xsl:otherwise>
            <a href="#" class="fam-set-link" data-set-num="{@ref}"
               title="Show set {@ref} in the Sets tab"><xsl:value-of select="@ref"/></a>
          </xsl:otherwise>
        </xsl:choose>
        <xsl:text> </xsl:text>
        <xsl:call-template name="analysis"/>
        <xsl:call-template name="reflexes">
          <xsl:with-param name="rfx" select="key('set', @ref)//rfx"/>
        </xsl:call-template>
      </div>
      <xsl:call-template name="more"/>
    </div>
  </xsl:template>

  <!-- + *za-to bcs zato (in no set) -->
  <xsl:template match="family/joined">
    <div class="fam-joined">
      <div class="fam-line">
        <span class="fam-plus">+ </span>
        <xsl:call-template name="analysis"/>
        <xsl:call-template name="reflexes">
          <xsl:with-param name="rfx" select="rfx"/>
        </xsl:call-template>
        <span class="fam-fn"> (in no set)</span>
      </div>
      <xsl:call-template name="more"/>
    </div>
  </xsl:template>

  <!-- the analysis shown, its functions, and "… n more" for the others -->
  <xsl:template name="analysis">
    <span class="fam-lx">*<xsl:value-of select="analysis[1]"/></span>
    <xsl:if test="string(analysis[1]/@fn)">
      <xsl:text> </xsl:text>
      <span class="fam-fn"><xsl:value-of select="analysis[1]/@fn"/></span>
    </xsl:if>
    <xsl:if test="count(analysis) &gt; 1">
      <xsl:text> </xsl:text>
      <button type="button" class="fam-more" data-more="{count(analysis) - 1}"
              aria-expanded="false">… <xsl:value-of select="count(analysis) - 1"/> more</button>
    </xsl:if>
  </xsl:template>

  <xsl:template name="more">
    <xsl:if test="count(analysis) &gt; 1">
      <div class="fam-more-list">
        <xsl:for-each select="analysis[position() &gt; 1]">
          <div>
            <span class="fam-lx">*<xsl:value-of select="."/></span>
            <xsl:if test="string(@fn)">
              <xsl:text> </xsl:text>
              <span class="fam-fn"><xsl:value-of select="@fn"/></span>
            </xsl:if>
          </div>
        </xsl:for-each>
      </div>
    </xsl:if>
  </xsl:template>

  <xsl:template name="reflexes">
    <xsl:param name="rfx"/>
    <xsl:for-each select="$rfx">
      <xsl:choose>
        <xsl:when test="position() = 1"> · </xsl:when>
        <xsl:otherwise>, </xsl:otherwise>
      </xsl:choose>
      <span class="fam-rfx" title="{gl}">
        <xsl:value-of select="lg"/>
        <xsl:text> </xsl:text>
        <i><xsl:value-of select="lx"/></i>
      </span>
    </xsl:for-each>
  </xsl:template>

</xsl:stylesheet>
