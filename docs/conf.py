# Configuration file for the Sphinx documentation builder.
#
# This file only contains a selection of the most common options. For a full
# list see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# -- Path setup --------------------------------------------------------------

# If extensions (or modules to document with autodoc) are in another directory,
# add these directories to sys.path here. If the directory is relative to the
# documentation root, use os.path.abspath to make it absolute, like shown here.
#
import inspect
import importlib
import json
import re
import sys
import time

import os
import os.path

from datetime import date

import sphinx.util.requests

sc_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, sc_root)
import siliconcompiler  # noqa E402
sys.path.insert(0, os.path.join(sc_root, 'docs', '_ext'))

from siliconcompiler.schema.docs import get_codeurl, resolve_codeurl  # noqa E402

# Both are loaded as extensions below; imported here as well for the names of the
# files they generate, which linkcheck_ignore needs.
import llmstxt  # noqa E402
import schemadump  # noqa E402


# -- Project information -----------------------------------------------------

project = 'SiliconCompiler'
copyright = f'2020-{date.today().year}, Zero ASIC'
author = 'SiliconCompiler Authors'

version = siliconcompiler.__version__
release = version

# Inject the authors list from _metadata.py as a variable |authors| that can be
# inserted into rst.
rst_epilog = f"""
.. |authors| replace:: {', '.join(siliconcompiler._metadata.authors)}
"""

# -- General configuration ---------------------------------------------------

# Add any Sphinx extension module names here, as strings. They can be
# extensions coming with Sphinx (named 'sphinx.ext.*') or your custom
# ones.
extensions = [
    'sphinx.ext.autodoc',
    'sphinx.ext.napoleon',
    'sphinx.ext.imgconverter',
    'sphinx.ext.autosummary',
    'sphinx.ext.intersphinx',
    'sphinx.ext.graphviz',
    "sphinx.ext.linkcode",
    'siliconcompiler.schema.docs.schemagen',
    'requirements',
    'installgen',
    'graphgen',
    'examplegen',
    'resolvergen',
    'servererrors',
    'llmstxt',
    'schemadump'
]

# Add any paths that contain templates here, relative to this directory.
templates_path = ['_templates']

# List of patterns, relative to source directory, that match files and
# directories to ignore when looking for source files.
# This pattern also affects html_static_path and html_extra_path.
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store', '.venv/**']

# The name of the Pygments (syntax highlighting) style to use.
pygments_style = 'friendly'

suppress_warnings = []

# Resolve standard-library types so they link to the Python documentation
# instead of rendering as dead text.
#
# Deliberately limited to one mapping. An unreachable inventory logs a warning
# with no subtype, so it cannot be filtered with suppress_warnings, and with
# SPHINXOPTS set to -W that turns a transient network failure into a failed docs
# build. Every additional mapping is another host that can take the build down,
# so a new one needs to earn its keep: packaging and pandas were tried and
# dropped, resolving one name between them.
intersphinx_mapping = {
    'python': ('https://docs.python.org/3', None),
}
intersphinx_timeout = 15

# Diagrams are kept as .dot sources and rendered at build time by
# sphinx.ext.graphviz, so they can be edited without anyone remembering to re-run
# `dot` and commit the result. SVG rather than the default PNG: it stays sharp at
# any zoom and the text in it is selectable and searchable.
graphviz_output_format = 'svg'

# -- Options for HTML output -------------------------------------------------

# The theme to use for HTML and HTML Help pages.  See the documentation for
# a list of builtin themes.
#
html_theme = 'pydata_sphinx_theme'

# Read the Docs serves every tag and branch at its own URL, so search engines
# index them all. Without a canonical link, a query for "siliconcompiler install"
# can land a reader on a years-old version -- which matters more than usual here,
# because the pre-0.3x API is entirely different from the current one and nothing
# on the page says so.
#
# Read the Docs injects this per build; locally it is unset, which disables the
# tag rather than emitting a wrong one.
html_baseurl = os.environ.get("READTHEDOCS_CANONICAL_URL", "")

# Version slug of the build ("latest", "stable", or a tag such as "v0.38.2").
_rtd_version = os.environ.get("READTHEDOCS_VERSION", "")

_docs_url = "https://docs.siliconcompiler.com/en"

html_theme_options = {
    "collapse_navigation": True,
    "show_toc_level": 2,   # this automatically displays two levels
    "logo": {
        "image_light": 'sc_logo_with_text.png',
        "image_dark": 'sc_logo_with_text.png',
    },
    "github_url": "https://github.com/siliconcompiler/siliconcompiler",  # these are top right

    # Add light/dark mode and documentation version switcher:
    "navbar_end": ["theme-switcher", "version-switcher", "navbar-icon-links"],
    "footer_start": ["copyright", "version"],

    # The switcher list is served from one place -- the stable build -- so every
    # version, including this one, offers the same choices. See write_switcher().
    "switcher": {
        "json_url": f"{_docs_url}/stable/_static/switcher.json",
        # Matches an entry below to highlight the current version in the
        # dropdown. Tagged builds carry a real version; the dev branch is
        # published as "latest" and matches on the slug instead.
        "version_match": "latest" if _rtd_version == "latest" else version,
    },
    # Do NOT fetch json_url at build time. The theme warns when it cannot reach
    # the URL, and SPHINXOPTS sets -W, so a transient network failure would fail
    # the build. The switcher itself is populated client-side and is unaffected.
    # Same reasoning as the single intersphinx mapping above.
    "check_switcher": False,

    # Warn readers who land on anything other than the current release. The
    # banner text is chosen by comparing this build's version against the
    # "preferred" entry in switcher.json.
    "show_version_warning_banner": True,
}


def write_switcher(app, exception):
    """Emit the version switcher list into the build output.

    Generated rather than checked in so that the "preferred" version is always
    the version that actually built it. ``json_url`` points at the stable build's
    copy, so the file everyone fetches is written by the stable tag and names the
    real current release -- no release-checklist step to forget, which is the
    failure mode this whole audit is about.
    """
    if exception is not None or app.builder.name != "html":
        return

    switcher = [
        {
            "name": f"{version} (stable)",
            "version": version,
            "url": f"{_docs_url}/stable/",
            "preferred": True,
        },
        {
            "name": "dev",
            "version": "latest",
            "url": f"{_docs_url}/latest/",
        },
    ]

    static = os.path.join(app.outdir, "_static")
    os.makedirs(static, exist_ok=True)
    with open(os.path.join(static, "switcher.json"), "w") as f:
        json.dump(switcher, f, indent=2)


def setup(app):
    app.connect("build-finished", write_switcher)

# Custom sidebar templates, must be a dictionary that maps document names
# to template names.
#
# The default sidebars (for documents that don't match any pattern) are
# defined by theme itself.  Builtin themes are using these templates by
# default: ``['localtoc.html', 'relations.html', 'sourcelink.html',
# 'searchbox.html']``.


html_sidebars = {
  "index": []
}

# Add any paths that contain custom static files (such as style sheets) here,
# relative to this directory. They are copied after the builtin static files,
# so a file named "default.css" will overwrite the builtin "default.css".
html_title = "%s v%s Manual" % (project, version)
html_static_path = ['_static']

html_css_files = [
    'css/custom.css',
]

# Rank hand-written prose above the auto-generated reference tree. See the
# comment block in the scorer itself for why this is needed.
html_search_scorer = '_static/search_scorer.js'
html_context = {"default_mode": "light"}
html_use_modindex = True
html_copy_source = False
html_domain_indices = False
html_file_suffix = '.html'


plot_html_show_formats = False
plot_html_show_source_link = False

# -- Options for Latex output ------------------------------------------------

# Allow linebreaks on underscores (fixes long cell names running past end of
# table cells)
latex_preamble = r"""\newcommand{\origunderscore}{}
\let\origunderscore\_
\renewcommand{\_}{\allowbreak\origunderscore}
\setcounter{tocdepth}{4}

% pdflatex fails hard on any character it has no definition for -- "Unicode
% character Sigma (U+03A3) not set up for use with LaTeX", and no PDF at all.
% Sphinx declares the punctuation and box-drawing characters our prose already
% uses; these are the ones it does not, and that EDA writing reaches for. A
% missing declaration is a build failure rather than a rendering glitch, so the
% cost of listing them ahead of time is nil.
\DeclareUnicodeCharacter{03A3}{\ensuremath{\Sigma}}
\DeclareUnicodeCharacter{0394}{\ensuremath{\Delta}}
\DeclareUnicodeCharacter{03A9}{\ensuremath{\Omega}}
\DeclareUnicodeCharacter{03BC}{\ensuremath{\mu}}
\DeclareUnicodeCharacter{03C0}{\ensuremath{\pi}}
\DeclareUnicodeCharacter{03C3}{\ensuremath{\sigma}}
\DeclareUnicodeCharacter{2190}{\ensuremath{\leftarrow}}
\DeclareUnicodeCharacter{2192}{\ensuremath{\rightarrow}}
\DeclareUnicodeCharacter{2194}{\ensuremath{\leftrightarrow}}
\DeclareUnicodeCharacter{21D2}{\ensuremath{\Rightarrow}}
\DeclareUnicodeCharacter{2260}{\ensuremath{\neq}}
\DeclareUnicodeCharacter{2264}{\ensuremath{\leq}}
\DeclareUnicodeCharacter{2265}{\ensuremath{\geq}}
\DeclareUnicodeCharacter{00D7}{\ensuremath{\times}}
% Authors reach for whichever of these their keyboard offers; Unicode treats
% them as compatibility equivalents, so accept both spellings of each.
\DeclareUnicodeCharacter{00B5}{\ensuremath{\mu}}
\DeclareUnicodeCharacter{2126}{\ensuremath{\Omega}}
\DeclareUnicodeCharacter{00C5}{\AA}
\DeclareUnicodeCharacter{212B}{\AA}
\DeclareUnicodeCharacter{00B0}{\ensuremath{^\circ}}
"""

# Grouping the document tree into LaTeX files. List of tuples
# (source start file, target name, title, author, document class [howto/manual]).

latex_elements = {
    'extraclassoptions': 'openany,oneside',  # Don't add blank pages after some chapters
    'preamble': latex_preamble
}

latex_use_modindex = False

# Some vendor documentation sites are slow; 5s produced spurious timeouts.
linkcheck_timeout = 15

# External links flake, so linkcheck runs on a schedule rather than per-PR --
# see .github/workflows/docs.yml.
linkcheck_retries = 2


# A gateway error (502, 504) is a server failing to answer, not a broken link.
# Sphinx already declines to call a 503 broken for that reason, but reports these,
# and makes its linkcheck_retries attempts back to back -- all inside the same
# burst. Issue #5635 was two GitHub repository pages that answered 504 to every
# attempt while the pages checked around them loaded. Retry once after a pause;
# a link still failing is reported as before. This is the session Sphinx makes
# every request with, so the intersphinx fetch gets the retry too.
class _GatewayRetrySession(sphinx.util.requests._Session):
    def request(self, *args, **kwargs):
        response = super().request(*args, **kwargs)
        if response.status_code not in (502, 504):
            return response
        response.close()
        time.sleep(30)
        return super().request(*args, **kwargs)


sphinx.util.requests._Session = _GatewayRetrySession

# GitHub rewrites Markdown heading anchors to "user-content-*" in the HTML it
# serves and restores the original ids client-side. linkcheck fetches the raw
# HTML, so it can never resolve an anchor into a README and reports every one as
# broken. Check that those pages exist, but not their fragments.
# Only the Markdown-rendering pages need this. Issue and source links serve
# their anchors in the HTML linkcheck sees, so they stay checked.
linkcheck_anchors_ignore_for_url = [
    r"https://github\.com/[^/]+/[^/]+/?$",   # repository landing page (its README)
    r"https://github\.com/.*\.md$",          # any other Markdown file
    r"https://gitlab\.com/[^/]+/[^/]+/?$",   # GitLab renders its README client-side too
]

# Redirects we know about and do not want reported. Everything else still is:
# a redirect is usually a link that has moved and should be updated at source.
linkcheck_allowed_redirects = {
    # GitHub bounces an unauthenticated client through the login page. The link
    # is correct; the checker simply is not signed in.
    r"https://github\.com/.*/issues/new/choose": r"https://github\.com/login.*",
    # A Read the Docs *root* redirects to its default version. Ours are fixed at
    # source; these belong to lambdapdk and other projects we do not publish.
    # Anchored: Sphinx matches these with re.match, so without the $ this would
    # also wave through a moved deep page, which is a link worth reporting.
    r"https://[^/]+\.readthedocs\.io/?$": r"https://[^/]+\.readthedocs\.io/en/[^/]+/$",
    # In the historical package changelog, which is a record and not edited.
    r"https://psutil\.readthedocs\.io/en/latest/$": r"https://psutil\.io/$",
    # PNNL's GitLab bounces an unauthenticated client to its sign-in page, so
    # soda-opt's documentation link reports as redirected on every run. The
    # link is correct and there is no public replacement: soda-opt's own docs
    # live on that server, and pnnl.github.io/soda-opt does not exist.
    # Keyed on the host but constrained by the target: a project that actually
    # moved redirects to its new location, not to the login page, and so is
    # still reported. Left unanchored because GitLab may append a
    # ?redirect_to= query to the sign-in URL.
    r"https://gitlab\.pnnl\.gov/.*": r"https://gitlab\.pnnl\.gov/users/sign_in",
}

# Being rate-limited by a host is not a broken link; back off and retry rather
# than failing the run. These two settings only work as a pair, so change them
# together.
#
# github.com answers 429 with no Retry-After, which puts Sphinx on its own
# backoff: the first 429 for a host parks it for 60s and each further 429
# doubles that, and the moment a doubled value exceeds the ceiling below the
# link is reported broken instead. The doublings are driven by 429s, not by
# elapsed time -- once one worker parks the host the others requeue rather than
# request, but every worker already in flight still gets its own 429. So a
# single burst can double once per worker, and the ceiling has to absorb one
# 429 per worker or the run reports a working link as broken.
#
# At the previous 60.0 the ceiling absorbed exactly one: the second worker in a
# burst doubled to 120s, blew the ceiling and had its link called broken. That is
# issues #5323 and #5394 -- both of them install-script links that were, and
# still are, perfectly valid. 300.0 (Sphinx's own default) absorbs four, parking
# the host for 60s, 120s, 240s and then 300s, because Sphinx clamps a doubling
# that overshoots down to the ceiling once before giving up on the next one.
#
# Four absorbed leaves no margin at the default five workers, so the workers are
# held to three: a burst can now cost at most 60s, 120s and 240s of parking, and
# there is a spare doubling in hand. Three rather than five also spreads the
# ~140 generated install-script links out enough to make the 429 less likely to
# begin with, and costs a couple of minutes in a step that takes ten and is
# allowed thirty, most of which is the docs build rather than the network.
linkcheck_rate_limit_timeout = 300.0
linkcheck_workers = 3

# Skip the auto-generated "File: <source>.py" links emitted by autodoc/linkcode
# and the schema generators. There are ~1100 of them, they are all mechanically
# constructed by get_codeurl() from a single version tag, and hammering
# github.com with them is what gets a linkcheck run rate-limited before it
# reaches anything interesting.
#
# The install-script links (.sh) are deliberately *not* skipped even though they
# are generated the same way: there are only ~130, they exercise the same
# version tag, and a stale entry in the install table is user-facing.
#
# The ref is a release tag on a tagged build and a commit hash otherwise (see
# get_codeurl), so match both. Matching only the tag form is what let ~1100
# generated links back into the run and got it rate-limited before it reached
# the handful of hand-written links worth checking.
#
# The machine-readable artifacts are skipped for a different reason. They are
# written into the root of the HTML output at build-finished time, so they exist in
# the published site and never in the source tree -- and linkcheck resolves a
# relative link against the *source* directory, so it reports all three as broken
# on every run no matter what the site serves. Nothing about the link is wrong and
# nothing in the source tree can make it right, so the check has nothing to say
# here. The names come from the generators so that renaming an artifact cannot
# leave a stale exemption behind, and machine_readable.rst is held to the same
# names by tests/docs/test_machine_readable.py.
_artifacts = (llmstxt.SHORT_OUTPUT, llmstxt.FULL_OUTPUT, schemadump.OUTPUT)

linkcheck_ignore = [
    r"https://github\.com/siliconcompiler/[^/]+/blob/(v[0-9][^/]*|[0-9a-f]{7,40})/"
    r"[^\s]*\.py(#L\d+(-L\d+)?)?$",
    r"(\.\./)+(" + "|".join(re.escape(name) for name in _artifacts) + r")$",
]

# Modified from: https://github.com/readthedocs/sphinx-autoapi/issues/202#issuecomment-1048104024
code_url = get_codeurl()


def linkcode_resolve(domain, info):
    # Non-linkable objects from the starter kit in the tutorial.
    if domain != "py":
        return None

    assert domain == "py", "expected only Python objects"

    mod = importlib.import_module(info["module"])
    if "." in info["fullname"]:
        objname, attrname = info["fullname"].split(".")
        obj = getattr(mod, objname)
        try:
            # object is a method of a class
            obj = getattr(obj, attrname)
        except AttributeError:
            # object is an attribute of a class
            return None
    else:
        obj = getattr(mod, info["fullname"])

    try:
        file = inspect.getsourcefile(obj)
        lines = inspect.getsourcelines(obj)
    except (TypeError, OSError):
        # TypeError: e.g. a typing.Union. OSError: no Python source, e.g. a
        # class a C extension defines, such as sc_leflib.LefParseError.
        return None

    path = resolve_codeurl(file)

    if path:
        start, end = lines[1], lines[1] + len(lines[0]) - 1

        return f"{path}#L{start}-L{end}"
    return None
