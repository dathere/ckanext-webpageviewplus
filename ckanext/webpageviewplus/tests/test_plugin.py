import re

import pytest
from bs4 import BeautifulSoup

import ckan.model as model
from ckan.plugins import plugin_loaded
from ckan.plugins.toolkit import ValidationError, url_for
from ckan.tests import factories, helpers
from ckanext.webpageviewplus.plugin import WebpageviewplusPlugin, is_http_url


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.usefixtures("with_plugins")
def test_plugin_loaded():
    assert plugin_loaded("webpage_view_plus")


# non_clean_db (not clean_db) so a misconfigured run can't wipe a real database.
@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
class TestWebpageViewPlus:
    @pytest.mark.ckan_config("ckan.views.default_views", "")
    def test_view_shown_on_resource_page(self, app):
        dataset = factories.Dataset()
        resource = factories.Resource(
            package_id=dataset["id"], url="http://some.website.html"
        )
        resource_view = factories.ResourceView(
            resource_id=resource["id"],
            view_type="webpage_view_plus",
            page_url="http://some.other.website.html",
        )

        url = url_for(
            "{}_resource.read".format(dataset["type"]),
            id=dataset["name"],
            resource_id=resource["id"],
        )
        response = app.get(url)

        assert resource_view["page_url"] in response

    @pytest.mark.parametrize(
        "fmt,url,expected",
        [
            ("HTML", "http://example.com/data", True),
            ("", "http://example.com/page.htm", True),
            ("CSV", "http://example.com/data.csv", False),
            ("", "https://example.com/page.html?download=1", True),
            ("", "https://example.com/page.HTML#top", True),
            ("", "https://example.com/html", False),
            ("", "https://example.com/data.csv?f=x.html", False),
            (None, "http://example.com/page.htm", True),
        ],
    )
    @pytest.mark.ckan_config("ckanext.webpageviewplus.formats", "html htm")
    def test_can_view(self, fmt, url, expected):
        plugin = WebpageviewplusPlugin()
        assert plugin.can_view({"resource": {"format": fmt, "url": url}}) is expected

    @pytest.mark.parametrize(
        "page_url",
        ["javascript:alert(document.domain)", "data:text/html,<b>x</b>", "/relative/page.html"],
    )
    def test_non_http_page_url_rejected_on_save(self, page_url):
        resource = factories.Resource(url="http://some.website.html")
        with pytest.raises(ValidationError) as e:
            factories.ResourceView(
                resource_id=resource["id"],
                view_type="webpage_view_plus",
                page_url=page_url,
            )
        assert "page_url" in e.value.error_dict


@pytest.mark.parametrize(
    "url,expected",
    [
        ("http://example.com/page.html", True),
        ("HTTPS://example.com/page.html", True),
        ("javascript:alert(1)", False),
        (" javascript:alert(1)", False),
        ("JaVaScRiPt:alert(1)", False),
        ("java\tscript:alert(1)", False),
        ("data:text/html,x", False),
        ("//example.com/page.html", False),
        ("/page.html", False),
        ("https://", False),
        ("", False),
        (None, False),
        # Hosts this parser and a browser's could read differently.
        ("https://%63kan.example.org/p", False),
        ("https://ckan.example.org\\@evil.com/p", False),
        ("https:\\\\ckan.example.org/p", False),
        ("https://user@ckan.example.org/p", False),
        ("https://\uff43kan.example.org/p", False),
        ("http://0x7f.1/p", False),
        ("http://2130706433/p", False),
        ("http://127.1/p", False),
        ("https://ckan.example.org:99999/p", False),
        ("https://ckan example.org/p", False),
        ("http://127.0.0.1:5000/p", True),
        ("http://[::1]/p", True),
        ("https://ckan.example.org./p", True),
        ("https://xn--bcher-kva.example/p", True),
    ],
)
def test_is_http_url(url, expected):
    assert is_http_url(url) is expected


@pytest.mark.parametrize(
    "page_url,resource_url,expected",
    [
        ("https://example.com/a.html", "javascript:alert(1)", "https://example.com/a.html"),
        ("", "http://example.com/b.html", "http://example.com/b.html"),
        ("", "javascript:alert(1)", None),
        ("javascript:alert(1)", "http://example.com/b.html", None),
    ],
)
@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.usefixtures("with_plugins")
def test_frame_url_checked_at_render(page_url, resource_url, expected):
    variables = WebpageviewplusPlugin().setup_template_variables(
        {},
        {
            "resource_view": {"page_url": page_url},
            "resource": {"url": resource_url},
        },
    )
    frame = variables["frame"]
    assert (frame.src if frame else None) == expected


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
def test_new_view_form_renders(app):
    sysadmin = factories.SysadminWithToken()
    dataset = factories.Dataset()
    resource = factories.Resource(
        package_id=dataset["id"], url="http://some.website.html"
    )
    url = url_for(
        "{}_resource.edit_view".format(dataset["type"]),
        id=dataset["name"],
        resource_id=resource["id"],
        view_type="webpage_view_plus",
    )
    response = app.get(url, headers={"Authorization": sysadmin["token"]})
    assert response.status_code == 200
    assert 'name="page_url"' in response


def _form(app, resource):
    sysadmin = factories.SysadminWithToken()
    dataset = model.Package.get(resource["package_id"])
    url = url_for("{}_resource.edit_view".format(dataset.type), id=dataset.name,
                  resource_id=resource["id"], view_type="webpage_view_plus")
    return BeautifulSoup(app.get(url, headers={"Authorization": sysadmin["token"]}).body,
                         "html.parser")


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
def test_external_offered_for_uploads(app, local_storage):
    # An upload's view may frame a third-party page (Microsoft's Office
    # viewer for an uploaded .docx); the save check refuses External for
    # the upload itself.
    import io
    from werkzeug.datastructures import FileStorage

    dataset = factories.Dataset()
    upload = factories.Resource(
        package_id=dataset["id"], url="minutes.docx", url_type="upload",
        upload=FileStorage(io.BytesIO(b"PK"), filename="minutes.docx"))
    offered = lambda r: [o["value"] for o in _form(app, r).select("#field-preset option")]
    assert "external" in offered(upload)
    with pytest.raises(ValidationError):
        helpers.call_action(
            "resource_view_create", context={"ignore_auth": True},
            resource_id=upload["id"], view_type="webpage_view_plus", title="Doc",
            preset="external")


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
@pytest.mark.parametrize("hardened", [
    pytest.param(False, marks=pytest.mark.ckan_config(
        "ckanext.webpageviewplus.harden_downloads", "false")),
    True,
])
def test_form_says_external_runs_as_interactive_only_without_sandboxed_downloads(
    app, hardened
):
    # No content origin either way: sandboxed downloads are enough.
    sysadmin = factories.SysadminWithToken()
    dataset = factories.Dataset()
    resource = factories.Resource(package_id=dataset["id"], url="https://pages.example.com/a")
    url = url_for(
        "{}_resource.edit_view".format(dataset["type"]),
        id=dataset["name"],
        resource_id=resource["id"],
        view_type="webpage_view_plus",
    )
    body = app.get(url, headers={"Authorization": sysadmin["token"]}).body
    assert "External: a trusted third-party site, no sandbox" in body
    assert ("runs as Interactive for now" in body) is not hardened


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckanext.webpageviewplus.harden_downloads", "false")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
@pytest.mark.parametrize("preset, says", [
    ("external", "External needs this site to sandbox downloads"),
    ("data-schematic", "This preset needs a separate domain for uploads"),
])
def test_degraded_warning_names_what_the_preset_needs(app, preset, says):
    sysadmin = factories.SysadminWithToken()
    dataset = factories.Dataset()
    resource = factories.Resource(package_id=dataset["id"], url="https://pages.example.com/a")
    view = helpers.call_action(
        "resource_view_create", context={"user": sysadmin["name"], "ignore_auth": True},
        resource_id=resource["id"], view_type="webpage_view_plus", title="Report",
        preset=preset)
    url = url_for(
        "{}_resource.edit_view".format(dataset["type"]),
        id=dataset["name"],
        resource_id=resource["id"],
        view_id=view["id"],
    )
    body = app.get(url, headers={"Authorization": sysadmin["token"]}).body
    assert says in body


PDF_LINK = "https://docs.example.com/plan.pdf"
PDF_BLANK = "this PDF stays blank with this preset"
USE_EXTERNAL = "the External preset shows it"
LINK_INSTEAD = "Link to the PDF instead"


def _view_form(app, resource, **fields):
    sysadmin = factories.SysadminWithToken()
    view = helpers.call_action(
        "resource_view_create", context={"user": sysadmin["name"], "ignore_auth": True},
        resource_id=resource["id"], view_type="webpage_view_plus", title="Plan", **fields)
    dataset = model.Package.get(resource["package_id"])
    url = url_for("{}_resource.edit_view".format(dataset.type), id=dataset.name,
                  resource_id=resource["id"], view_id=view["id"])
    return app.get(url, headers={"Authorization": sysadmin["token"]}).body


# Chrome won't run its PDF viewer in a sandboxed frame.
@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
class TestPdfInSandboxWarning:
    @pytest.mark.parametrize("preset", ["strict", "interactive"])
    def test_sandboxed_link_points_to_external(self, app, preset):
        resource = factories.Resource(url=PDF_LINK, format="PDF")
        body = _view_form(app, resource, preset=preset)
        assert PDF_BLANK in body
        assert USE_EXTERNAL in body

    def test_external_has_no_warning(self, app):
        resource = factories.Resource(url=PDF_LINK, format="PDF")
        assert PDF_BLANK not in _view_form(app, resource, preset="external")

    @pytest.mark.ckan_config("ckanext.webpageviewplus.harden_downloads", "false")
    def test_degraded_external_warns_without_offering_it(self, app):
        resource = factories.Resource(url=PDF_LINK, format="PDF")
        body = _view_form(app, resource, preset="external")
        assert PDF_BLANK in body
        assert USE_EXTERNAL not in body
        assert LINK_INSTEAD in body

    # External is still sandboxed on CKAN's own host, so it isn't offered.
    @pytest.mark.ckan_config("ckanext.webpageviewplus.site_aliases", "ckan-alias.example.net")
    def test_own_host_is_not_offered_external(self, app):
        resource = factories.Resource(
            url="https://ckan-alias.example.net/plan.pdf", format="PDF")
        body = _view_form(app, resource, preset="interactive")
        assert PDF_BLANK in body
        assert USE_EXTERNAL not in body
        assert LINK_INSTEAD in body

    def test_page_url_decides_over_the_resource(self, app):
        pdf_resource = factories.Resource(url=PDF_LINK, format="PDF")
        body = _view_form(app, pdf_resource, preset="interactive",
                          page_url="https://pages.example.com/plan")
        assert PDF_BLANK not in body
        csv_resource = factories.Resource(url="https://docs.example.com/a.csv", format="CSV")
        body = _view_form(app, csv_resource, preset="interactive", page_url=PDF_LINK)
        assert PDF_BLANK in body

    def test_not_for_other_pages(self, app):
        resource = factories.Resource(url="https://pages.example.com/a", format="HTML")
        assert PDF_BLANK not in _view_form(app, resource, preset="interactive")

    def test_new_view_form(self, app):
        resource = factories.Resource(url=PDF_LINK, format="PDF")
        warning = _form(app, resource).find(string=re.compile(PDF_BLANK))
        assert warning is not None

    def test_upload_is_never_offered_external(self, app, local_storage):
        import io
        from werkzeug.datastructures import FileStorage

        upload = factories.Resource(
            url="plan.pdf", url_type="upload", format="PDF",
            upload=FileStorage(io.BytesIO(b"%PDF-1.4"), filename="plan.pdf"))
        body = str(_form(app, upload))
        assert PDF_BLANK in body
        assert USE_EXTERNAL not in body
        assert LINK_INSTEAD in body


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckanext.webpageviewplus.allowed_hosts", "pages.example.com charts.example.org")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
def test_form_help_text_is_linked_to_its_fields(app):
    sysadmin = factories.SysadminWithToken()
    dataset = factories.Dataset()
    resource = factories.Resource(package_id=dataset["id"], url="https://pages.example.com/a")
    url = url_for(
        "{}_resource.edit_view".format(dataset["type"]),
        id=dataset["name"],
        resource_id=resource["id"],
        view_type="webpage_view_plus",
    )
    html = BeautifulSoup(
        app.get(url, headers={"Authorization": sysadmin["token"]}).body, "html.parser")
    for field in ("page_url", "preset", "height_mode", "height_value",
                  "hide_controls", "consent_gate"):
        control = html.find(id="field-" + field)
        assert control["aria-describedby"] == "help-" + field
        assert html.find(id="help-" + field).get_text(strip=True)
    help_text = html.find(id="help-page_url").get_text()
    assert "pages.example.com, charts.example.org" in help_text
    from ckanext.webpageviewplus import services
    assert ", ".join(services.NAMES) in help_text


@pytest.fixture
def content_origin(monkeypatch):
    """Simulate phase 3, where uploads are served from their own origin."""
    from ckanext.webpageviewplus import settings

    monkeypatch.setattr(
        settings, "content_origin", lambda: "https://usercontent.example.net"
    )
    monkeypatch.setattr(settings, "signing_secret", lambda: "s" * 32)


WATCH = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
EMBED = "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"


def _views(resource):
    return helpers.call_action("resource_view_list", id=resource["id"])


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckan.views.default_views", "webpage_view_plus")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
class TestDefaultViews:
    def test_service_link_gets_its_settings(self, content_origin):
        dataset = factories.Dataset()
        resource = factories.Resource(package_id=dataset["id"], url=WATCH, format="")
        [view] = _views(resource)
        assert view["view_type"] == "webpage_view_plus"
        assert (view["page_url"], view["preset"]) == (EMBED, "external")
        assert (view["height_mode"], view["height_value"]) == ("aspect", "16/9")
        assert view["title"] == "YouTube"

    @pytest.mark.ckan_config("ckanext.webpageviewplus.harden_downloads", "false")
    def test_none_where_the_settings_would_not_play(self):
        # Downloads not sandboxed: external would run as interactive, and
        # YouTube needs allow-same-origin.
        dataset = factories.Dataset()
        resource = factories.Resource(package_id=dataset["id"], url=WATCH, format="")
        assert _views(resource) == []

    def test_made_without_a_content_origin(self):
        # Sandboxed downloads are enough for external on a third-party page.
        dataset = factories.Dataset()
        resource = factories.Resource(package_id=dataset["id"], url=WATCH, format="")
        assert [v["view_type"] for v in _views(resource)] == ["webpage_view_plus"]

    def test_interactive_service_needs_no_content_origin(self):
        dataset = factories.Dataset()
        resource = factories.Resource(
            package_id=dataset["id"], url="https://datawrapper.dwcdn.net/abc12/1/")
        [view] = _views(resource)
        assert view["preset"] == "interactive"
        assert view["page_url"] == "https://datawrapper.dwcdn.net/abc12/"

    @pytest.mark.ckan_config("ckanext.webpageviewplus.allowed_hosts", "example.com")
    def test_none_for_a_host_the_site_does_not_allow(self, content_origin):
        dataset = factories.Dataset()
        resource = factories.Resource(package_id=dataset["id"], url=WATCH, format="")
        assert _views(resource) == []

    def test_office_links_left_out_by_default(self, content_origin):
        resource = factories.Resource(
            package_id=factories.Dataset()["id"],
            url="https://files.example.org/report.docx", format="DOCX")
        assert _views(resource) == []

    def test_notebook_links_left_out_by_default(self, content_origin):
        resource = factories.Resource(
            package_id=factories.Dataset()["id"],
            url="https://raw.githubusercontent.com/org/repo/main/analysis.ipynb")
        assert _views(resource) == []

    @pytest.mark.ckan_config("ckanext.webpageviewplus.default_view_services", "jupyter")
    def test_notebook_links_when_listed(self, content_origin):
        resource = factories.Resource(
            package_id=factories.Dataset()["id"],
            url="https://raw.githubusercontent.com/org/repo/main/analysis.ipynb")
        assert [v["title"] for v in _views(resource)] == ["Jupyter"]

    @pytest.mark.ckan_config("ckanext.webpageviewplus.default_view_services",
                             "youtube microsoft-office")
    def test_office_link_only_in_a_public_dataset(self, content_origin):
        url = "https://files.example.org/report.docx"
        public = factories.Resource(
            package_id=factories.Dataset()["id"], url=url, format="DOCX")
        assert [v["title"] for v in _views(public)] == ["Microsoft Office"]
        org = factories.Organization()
        private = factories.Resource(
            package_id=factories.Dataset(owner_org=org["id"], private=True)["id"],
            url=url, format="DOCX")
        assert _views(private) == []

    @pytest.mark.ckan_config("ckanext.webpageviewplus.default_view_services", "Datawrapper")
    def test_only_the_listed_services(self, content_origin):
        dataset = factories.Dataset()
        video = factories.Resource(package_id=dataset["id"], url=WATCH)
        chart = factories.Resource(
            package_id=dataset["id"], url="https://datawrapper.dwcdn.net/abc12/1/")
        assert _views(video) == []
        assert [v["title"] for v in _views(chart)] == ["Datawrapper"]

    @pytest.mark.ckan_config("ckanext.webpageviewplus.default_view_services", "")
    def test_no_services_when_empty(self, content_origin):
        resource = factories.Resource(package_id=factories.Dataset()["id"], url=WATCH)
        assert _views(resource) == []

    def test_none_for_html_pages_by_default(self, content_origin):
        resource = factories.Resource(
            package_id=factories.Dataset()["id"], url="https://example.com/page.html",
            format="HTML")
        assert _views(resource) == []

    @pytest.mark.ckan_config("ckanext.webpageviewplus.formats", "html htm")
    def test_listed_formats_get_a_plain_view(self, content_origin):
        resource = factories.Resource(
            package_id=factories.Dataset()["id"], url="https://example.com/page.html",
            format="HTML")
        [view] = _views(resource)
        assert (view["title"], view.get("page_url") or "") == ("Website", "")

    def test_explicit_settings_are_kept(self, content_origin):
        sysadmin = factories.Sysadmin()
        resource = factories.Resource(
            package_id=factories.Dataset()["id"], url="https://example.com/page")
        view = helpers.call_action(
            "resource_view_create", {"user": sysadmin["name"]},
            resource_id=resource["id"], view_type="webpage_view_plus",
            title="Mine", page_url=WATCH.replace("watch", "other"), preset="strict")
        assert (view["preset"], view["title"]) == ("strict", "Mine")
        # A preset alone also means the editor chose: no page URL is filled in.
        view = helpers.call_action(
            "resource_view_create", {"user": sysadmin["name"]},
            resource_id=helpers.call_action(
                "resource_create", package_id=resource["package_id"], url=WATCH)["id"],
            view_type="webpage_view_plus", title="Plain", preset="interactive")
        assert "page_url" not in view or not view["page_url"]

    def test_explicit_height_is_kept(self):
        sysadmin = factories.Sysadmin()
        resource = factories.Resource(
            package_id=factories.Dataset()["id"],
            url="https://datawrapper.dwcdn.net/abc12/1/")
        view = helpers.call_action(
            "resource_view_create", {"user": sysadmin["name"]},
            resource_id=resource["id"], view_type="webpage_view_plus",
            title="Tall", height_mode="fixed", height_value="900")
        assert view["page_url"] == "https://datawrapper.dwcdn.net/abc12/"
        assert (view["height_mode"], view["height_value"]) == ("fixed", "900")

    @pytest.mark.parametrize("url,expected", [
        (WATCH, True),
        ("https://example.com/data.csv", False),
    ])
    def test_can_view_service_links(self, content_origin, url, expected):
        plugin = WebpageviewplusPlugin()
        assert plugin.can_view(
            {"resource": {"format": "", "url": url}, "package": {}}) is expected

    def test_can_view_skips_uploads(self, content_origin):
        plugin = WebpageviewplusPlugin()
        assert not plugin.can_view({"resource": {
            "format": "DOCX", "url": "http://x/download/report.docx",
            "url_type": "upload"}, "package": {}})


def _view(user, resource_id, **fields):
    return helpers.call_action(
        "resource_view_create",
        context={"user": user["name"], "ignore_auth": True},
        resource_id=resource_id,
        view_type="webpage_view_plus",
        title="Report",
        **fields,
    )


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
class TestViewValidation:
    def test_default_preset_filled_in(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        view = _view(factories.Sysadmin(), resource["id"])
        assert view["preset"] == "interactive"

    def test_preset_must_be_allowed(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        with pytest.raises(ValidationError) as e:
            _view(factories.Sysadmin(), resource["id"], preset="bogus")
        assert "preset" in e.value.error_dict

    @pytest.mark.ckan_config("ckanext.webpageviewplus.presets", "strict interactive")
    def test_preset_outside_site_list_refused(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        with pytest.raises(ValidationError) as e:
            _view(factories.Sysadmin(), resource["id"], preset="external")
        assert "preset" in e.value.error_dict

    def test_external_refused_for_upload_on_own_origin(self, content_origin):
        resource = factories.Resource(url_type="upload", url="report.html")
        with pytest.raises(ValidationError) as e:
            _view(factories.Sysadmin(), resource["id"], preset="external")
        assert "preset" in e.value.error_dict

    def test_external_refused_for_pasted_content_url(self, content_origin):
        from ckanext.webpageviewplus import settings

        resource = factories.Resource(url="https://pages.example.com/a")
        page = settings.content_origin() + "/webpageviewplus/content/x/report.html"
        with pytest.raises(ValidationError) as e:
            _view(factories.Sysadmin(), resource["id"], page_url=page, preset="external")
        assert "preset" in e.value.error_dict

    def test_external_refused_for_page_on_site_url(self, ckan_config, content_origin):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        with pytest.raises(ValidationError) as e:
            _view(
                factories.Sysadmin(),
                resource["id"],
                preset="external",
                page_url=ckan_config["ckan.site_url"] + "/some/page.html",
            )
        assert "preset" in e.value.error_dict

    @pytest.mark.ckan_config("ckanext.webpageviewplus.site_aliases", "https://ckan-alias.example.net")
    def test_external_refused_for_alias_host(self, content_origin):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        with pytest.raises(ValidationError) as e:
            _view(
                factories.Sysadmin(),
                resource["id"],
                preset="external",
                page_url="http://ckan-alias.example.net:8080/page.html",
            )
        assert "preset" in e.value.error_dict

    def test_scripts_and_same_origin_refused_on_own_origin(self):
        resource = factories.Resource(url_type="upload", url="report.html")
        with pytest.raises(ValidationError) as e:
            _view(
                factories.Sysadmin(),
                resource["id"],
                sandbox="allow-scripts allow-same-origin",
            )
        assert "sandbox" in e.value.error_dict

    def test_data_schematic_allowed_on_upload(self):
        # Degrades to interactive, which keeps the page off CKAN's origin.
        resource = factories.Resource(url_type="upload", url="schematic.html")
        view = _view(factories.Sysadmin(), resource["id"], preset="data-schematic")
        assert view["preset"] == "data-schematic"

    def test_external_saves_without_content_origin(self):
        # Allowed, but renders as interactive (see test_frame).
        resource = factories.Resource(url="https://pages.example.com/a.html")
        view = _view(factories.Sysadmin(), resource["id"], preset="external")
        assert view["preset"] == "external"

    def test_external_refused_for_uploads(self):
        resource = factories.Resource(url_type="upload", url="report.html")
        with pytest.raises(ValidationError) as e:
            _view(factories.Sysadmin(), resource["id"], preset="external")
        assert "preset" in e.value.error_dict

    def test_data_schematic_with_same_origin_allowed_on_upload_with_content_origin(
        self, content_origin, local_storage
    ):
        resource = factories.Resource(url_type="upload", url="schematic.html")
        view = _view(factories.Sysadmin(), resource["id"], preset="data-schematic")
        assert view["preset"] == "data-schematic"

    @pytest.mark.ckan_config("ckanext.webpageviewplus.harden_downloads", "false")
    def test_scripts_and_same_origin_refused_for_any_page_without_sandboxed_downloads(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        with pytest.raises(ValidationError) as e:
            _view(
                factories.Sysadmin(),
                resource["id"],
                sandbox="allow-scripts allow-same-origin",
            )
        assert "sandbox" in e.value.error_dict

    def test_scripts_and_same_origin_allowed_for_third_party_without_content_origin(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        view = _view(
            factories.Sysadmin(),
            resource["id"],
            sandbox="allow-scripts allow-same-origin",
        )
        assert view["sandbox"] == "allow-scripts allow-same-origin"

    def test_external_saved_for_third_party_without_content_origin(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        view = _view(factories.Sysadmin(), resource["id"], preset="external")
        assert view["preset"] == "external"

    def test_external_allowed_for_third_party(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        view = _view(factories.Sysadmin(), resource["id"], preset="external")
        assert view["preset"] == "external"

    @pytest.mark.ckan_config("ckanext.webpageviewplus.allowed_hosts", "good.example.com")
    def test_allowed_hosts(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        _view(factories.Sysadmin(), resource["id"], page_url="https://good.example.com/x")
        with pytest.raises(ValidationError) as e:
            _view(factories.Sysadmin(), resource["id"], page_url="https://bad.example.com/x")
        assert "page_url" in e.value.error_dict

    @pytest.mark.parametrize(
        "mode,value",
        [("fixed", "tall"), ("viewport", "200"), ("aspect", "wide"), ("sideways", "1")],
    )
    def test_bad_height(self, mode, value):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        with pytest.raises(ValidationError):
            _view(factories.Sysadmin(), resource["id"], height_mode=mode, height_value=value)

    @pytest.mark.parametrize(
        "mode,value,expected",
        [
            ("", "800", ("fixed", "800")),  # a value with the preset's default
            ("", "16/9", ("aspect", "16/9")),
            ("", "80%", ("viewport", "80")),
            ("fixed", " 600px ", ("fixed", "600")),
            ("viewport", "70%", ("viewport", "70")),
        ],
    )
    def test_height_as_typed(self, mode, value, expected):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        view = _view(factories.Sysadmin(), resource["id"], height_mode=mode, height_value=value)
        assert (view["height_mode"], view["height_value"]) == expected

    def test_height_error_says_what_fits(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        with pytest.raises(ValidationError) as e:
            _view(factories.Sysadmin(), resource["id"], height_mode="viewport",
                  height_value="200")
        assert "1 to 100" in e.value.error_dict["height_value"][0]

    def test_sysadmin_sets_advanced_fields(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        view = _view(
            factories.Sysadmin(),
            resource["id"],
            sandbox="allow-scripts  allow-forms",
            allow="fullscreen, clipboard-write",
            referrer_policy="no-referrer",
        )
        assert view["sandbox"] == "allow-scripts allow-forms"
        assert view["allow"] == "fullscreen; clipboard-write"
        assert view["referrer_policy"] == "no-referrer"

    def test_denied_feature_refused(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        with pytest.raises(ValidationError) as e:
            _view(factories.Sysadmin(), resource["id"], allow="browsing-topics")
        assert "allow" in e.value.error_dict

    def test_editor_advanced_fields_dropped_on_create(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        view = _view(
            factories.User(), resource["id"], sandbox="allow-scripts allow-same-origin"
        )
        assert "sandbox" not in view

    @pytest.mark.ckan_config("ckanext.webpageviewplus.editor_can_loosen", "true")
    def test_editor_can_loosen(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        view = _view(factories.User(), resource["id"], sandbox="allow-scripts allow-forms")
        assert view["sandbox"] == "allow-scripts allow-forms"

    def test_editor_resave_keeps_sysadmin_settings(self):
        resource = factories.Resource(url="https://pages.example.com/a.html")
        view = _view(factories.Sysadmin(), resource["id"], sandbox="allow-scripts allow-forms")
        updated = helpers.call_action(
            "resource_view_update",
            context={"user": factories.User()["name"], "ignore_auth": True},
            id=view["id"],
            resource_id=resource["id"],
            view_type="webpage_view_plus",
            title="Renamed",
            preset="interactive",
        )
        assert updated["title"] == "Renamed"
        assert updated["sandbox"] == "allow-scripts allow-forms"


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckan.views.default_views", "")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
def test_rendered_iframe_attributes(app):
    dataset = factories.Dataset()
    resource = factories.Resource(
        package_id=dataset["id"], url="https://pages.example.com/a.html"
    )
    _view(
        factories.Sysadmin(),
        resource["id"],
        preset="strict",
        description="Quarterly report",
    )
    url = url_for(
        "{}_resource.read".format(dataset["type"]),
        id=dataset["name"],
        resource_id=resource["id"],
    )
    body = app.get(url).body
    assert 'sandbox=""' in body
    assert 'title="Report"' in body
    assert 'loading="lazy"' in body
    assert 'referrerpolicy="strict-origin-when-cross-origin"' in body
    assert "browsing-topics &#39;none&#39;" in body or "browsing-topics 'none'" in body
    assert "aria-describedby=" in body
    assert "frameborder" not in body
    assert 'data-module="data-viewer"' not in body
    assert 'data-frame-origin="https://pages.example.com"' in body
    assert 'data-opaque="true"' in body
    assert 'data-min-height="400"' in body
    assert "webpageviewplus.js" in body or "webpageviewplus-js" in body or "webpageviewplus/" in body


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckanext.webpageviewplus.presets", "strict")
@pytest.mark.ckan_config("ckanext.webpageviewplus.default_preset", "strict")
@pytest.mark.usefixtures("with_plugins")
def test_preset_removed_from_site_list_renders_as_default():
    variables = WebpageviewplusPlugin().setup_template_variables(
        {},
        {
            "resource_view": {"preset": "external"},
            "resource": {"url": "https://pages.example.com/a.html"},
        },
    )
    assert variables["frame"].preset == "strict"
    assert variables["frame"].sandbox == ""


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckanext.webpageviewplus.site_aliases", "::1 ckan-alias.example.net")
@pytest.mark.ckan_config("ckanext.webpageviewplus.allowed_hosts", "::1")
@pytest.mark.usefixtures("with_plugins")
def test_ipv6_hosts_in_settings_are_canonical():
    from ckanext.webpageviewplus import settings

    assert "[::1]" in settings.ckan_hosts()
    assert settings.allowed_hosts() == ["[::1]"]


@pytest.mark.parametrize("name", ["site_aliases", "allowed_hosts"])
def test_invalid_host_setting_stops_startup(name, monkeypatch):
    from ckan.exceptions import CkanConfigurationException
    from ckanext.webpageviewplus import settings

    values = {
        "presets": "strict interactive",
        "default_preset": "strict",
        "referrer_policy": "no-referrer",
        "min_height": 400,
        "max_height": 4000,
        "site_aliases": "",
        "allowed_hosts": "",
        name: "%63kan.example.org",
    }
    monkeypatch.setattr(settings, "_get", lambda key: values.get(key))
    with pytest.raises(CkanConfigurationException, match=name):
        settings.check()


def _render(app, view_fields, resource_url="https://pages.example.com/a.html"):
    dataset = factories.Dataset()
    resource = factories.Resource(package_id=dataset["id"], url=resource_url)
    _view(factories.Sysadmin(), resource["id"], **view_fields)
    return app.get(
        url_for("{}_resource.read".format(dataset["type"]), id=dataset["name"],
                resource_id=resource["id"])
    ).body


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckan.views.default_views", "")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
class TestControlBar:
    def test_shown_by_default(self, app):
        body = _render(app, {})
        assert 'role="toolbar"' in body
        assert 'href="https://pages.example.com/a.html" target="_blank" rel="noopener noreferrer"' in body
        assert 'data-webpageviewplus-action="fullscreen"' in body
        assert 'data-reload-url="https://pages.example.com/a.html"' in body

    def test_hidden_per_view(self, app):
        assert 'role="toolbar"' not in _render(app, {"hide_controls": "true"})

    @pytest.mark.ckan_config("ckanext.webpageviewplus.controls", "open")
    def test_site_chooses_buttons(self, app):
        body = _render(app, {})
        assert "Open in new tab" in body
        assert 'data-webpageviewplus-action="fullscreen"' not in body
        assert 'data-webpageviewplus-action="reload"' not in body

    @pytest.mark.ckan_config("ckanext.webpageviewplus.controls", "")
    def test_site_can_hide_all(self, app):
        body = _render(app, {})
        assert 'role="toolbar"' not in body
        assert "Open in new tab" not in body

    def test_expand_fallback_and_close(self, app):
        body = _render(app, {})
        assert 'data-webpageviewplus-action="fullscreen" data-expand-label="Expand"' in body
        assert 'data-webpageviewplus-action="close" hidden>Close</button>' in body

    def test_share_sends_the_ckan_page(self, app):
        body = _render(app, {})
        match = re.search(
            r'data-webpageviewplus-action="share" data-share-url="([^"]+)" '
            r'data-share-title="Report" hidden>Share</button>', body)
        assert match
        url = match.group(1).replace("&amp;", "&")
        assert url.startswith("http") and "/resource/" in url and "view_id=" in url

    @pytest.mark.ckan_config("ckanext.webpageviewplus.controls", "open reload")
    def test_share_and_expand_follow_the_site_list(self, app):
        body = _render(app, {})
        assert 'data-webpageviewplus-action="share"' not in body
        assert 'data-webpageviewplus-action="close"' not in body

    def test_one_open_link_with_bar(self, app):
        body = _render(app, {})
        assert body.count("Open in new tab") == 1
        assert "webpageviewplus-narrow-open" not in body

    def test_narrow_open_link_when_view_hides_bar(self, app):
        body = _render(app, {"hide_controls": "true"})
        assert ('class="btn btn-sm btn-outline-secondary webpageviewplus-narrow-open" '
                'href="https://pages.example.com/a.html" target="_blank" '
                'rel="noopener noreferrer"') in body

    @pytest.mark.ckan_config("ckanext.webpageviewplus.controls", "reload")
    def test_no_narrow_open_link_when_site_drops_open(self, app):
        body = _render(app, {"hide_controls": "true"})
        assert "Open in new tab" not in body


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckan.views.default_views", "")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
class TestAccessibilityMarkup:
    def test_skip_link_and_its_target(self, app):
        body = _render(app, {})
        match = re.search(r'<a class="webpageviewplus-skip" href="#([^"]+)">', body)
        assert match
        target = match.group(1)
        assert 'id="{}" class="webpageviewplus-after" tabindex="-1"'.format(target) in body
        # Past the frame, before the control bar.
        assert body.index("<iframe") < body.index('id="' + target) < body.index('role="toolbar"')

    def test_skip_target_kept_without_control_bar(self, app):
        body = _render(app, {"hide_controls": "true"})
        target = re.search(r'class="webpageviewplus-skip" href="#([^"]+)"', body).group(1)
        assert 'id="{}"'.format(target) in body

    def test_tap_to_interact_shield(self, app):
        body = _render(app, {})
        assert ('aria-label="Tap to interact: Report" hidden><span>Tap to interact</span>'
                '</button>') in body
        # Over the frame, so before it in the markup; shown by the script.
        assert body.index("data-webpageviewplus-shield") < body.index("<iframe")

    def test_live_region(self, app):
        body = _render(app, {})
        assert 'role="status" data-webpageviewplus-status' in body
        assert 'data-loaded="Report loaded"' in body


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckan.views.default_views", "")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
class TestModernExtras:
    @pytest.mark.ckan_config("ckanext.webpageviewplus.color_scheme", "light")
    def test_color_scheme_light(self, app):
        assert 'style="height:600px;color-scheme:light"' in _render(app, {})

    @pytest.mark.ckan_config("ckanext.webpageviewplus.color_scheme", "dark")
    def test_color_scheme_dark(self, app):
        assert 'style="height:600px;color-scheme:dark"' in _render(app, {})

    @pytest.mark.ckan_config("ckanext.webpageviewplus.color_scheme", "auto")
    def test_color_scheme_auto_leaves_it_to_the_viewer(self, app):
        body = _render(app, {})
        assert 'style="height:600px"' in body
        assert "color-scheme" not in body

    def test_color_scheme_off_by_default(self, app):
        assert "color-scheme" not in _render(app, {})

    def _page(self, app, headers=None, **resource_fields):
        dataset = factories.Dataset()
        resource = factories.Resource(
            package_id=dataset["id"], url="https://pages.example.com/a.html",
            **resource_fields)
        _view(factories.Sysadmin(), resource["id"])
        return app.get(
            url_for("{}_resource.read".format(dataset["type"]), id=dataset["name"],
                    resource_id=resource["id"]),
            headers=headers or {})

    def test_frame_without_save_data(self, app):
        response = self._page(app)
        assert "<iframe" in response.body
        assert "data-webpageviewplus-card" not in response.body
        assert "Save-Data" in response.headers.get("Vary", "")

    def test_load_on_tap_with_save_data(self, app):
        response = self._page(app, headers={"Save-Data": "on"}, size=5 * 1024 * 1024)
        body = response.body
        assert "data-webpageviewplus-card" in body
        assert re.search(r"data-webpageviewplus-load>Load \([^)]+\)</button>", body)
        # The frame waits in a template, so it isn't loaded.
        template = body[body.index("<template data-webpageviewplus-stage>"):]
        assert template.index("<iframe") < template.index("</template>")
        assert body.count("<iframe") == 1
        assert "Save-Data" in response.headers.get("Vary", "")

    def test_load_on_tap_without_size(self, app):
        body = self._page(app, headers={"Save-Data": "on"}).body
        assert "data-webpageviewplus-load>Load</button>" in body

    def test_narrow_width_default(self, app):
        assert '<div class="webpageviewplus" data-narrow-width="576">' in _render(app, {})

    @pytest.mark.ckan_config("ckanext.webpageviewplus.narrow_width", "0")
    def test_narrow_width_off(self, app):
        body = _render(app, {})
        assert '<div class="webpageviewplus">' in body
        assert "data-narrow-width" not in body

    def test_no_preconnect_for_third_party_page(self, app):
        assert 'rel="preconnect"' not in _render(app, {})


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckan.views.default_views", "")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
class TestCredentialless:
    def test_off_by_default(self, app):
        assert " credentialless" not in _render(app, {"preset": "strict"})

    @pytest.mark.ckan_config("ckanext.webpageviewplus.credentialless", "strict")
    def test_listed_preset_gets_attribute(self, app):
        assert " credentialless" in _render(app, {"preset": "strict"})
        assert " credentialless" not in _render(app, {"preset": "interactive"})


def test_unknown_control_stops_startup(monkeypatch):
    from ckan.exceptions import CkanConfigurationException
    from ckanext.webpageviewplus import settings

    real_get = settings._get
    monkeypatch.setattr(
        settings, "_get", lambda key: "open zoom" if key == "controls" else real_get(key)
    )
    with pytest.raises(CkanConfigurationException, match="controls"):
        settings.check()


def test_unknown_default_view_service_stops_startup(monkeypatch):
    from ckan.exceptions import CkanConfigurationException
    from ckanext.webpageviewplus import settings

    real_get = settings._get
    monkeypatch.setattr(settings, "_get", lambda key: "youtube tableau"
                        if key == "default_view_services" else real_get(key))
    with pytest.raises(CkanConfigurationException, match="default_view_services.*tableau"):
        settings.check()


def test_default_view_services_default_leaves_out_catch_alls():
    import os
    import yaml
    from ckanext.webpageviewplus import services

    path = os.path.join(os.path.dirname(services.__file__), "config_declaration.yaml")
    with open(path) as f:
        options = [o for group in yaml.safe_load(f)["groups"] for o in group["options"]]
    [option] = [o for o in options
                if o["key"] == "ckanext.webpageviewplus.default_view_services"]
    assert len(services.KEYS) == len(services.NAMES)  # no two names share a key
    assert sorted(option["default"].split()) == sorted(
        k for k in services.KEYS if k not in ("microsoft-office", "jupyter"))


def test_unknown_credentialless_preset_stops_startup(monkeypatch):
    from ckan.exceptions import CkanConfigurationException
    from ckanext.webpageviewplus import settings

    real_get = settings._get
    monkeypatch.setattr(
        settings, "_get",
        lambda key: "strict nope" if key == "credentialless" else real_get(key),
    )
    with pytest.raises(CkanConfigurationException, match="credentialless"):
        settings.check()


def test_unknown_color_scheme_stops_startup(monkeypatch):
    from ckan.exceptions import CkanConfigurationException
    from ckanext.webpageviewplus import settings

    real_get = settings._get
    monkeypatch.setattr(
        settings, "_get",
        lambda key: "dark;background:red" if key == "color_scheme" else real_get(key),
    )
    with pytest.raises(CkanConfigurationException, match="color_scheme"):
        settings.check()


def test_negative_narrow_width_stops_startup(monkeypatch):
    from ckan.exceptions import CkanConfigurationException
    from ckanext.webpageviewplus import settings

    real_get = settings._get
    monkeypatch.setattr(
        settings, "_get", lambda key: "-1" if key == "narrow_width" else real_get(key)
    )
    with pytest.raises(CkanConfigurationException, match="narrow_width"):
        settings.check()


def _privacy_page(app, view_fields=None, headers=None, **resource_fields):
    dataset = factories.Dataset()
    resource_fields.setdefault("url", "https://pages.example.com/a.html")
    resource = factories.Resource(package_id=dataset["id"], **resource_fields)
    _view(factories.Sysadmin(), resource["id"], **(view_fields or {}))
    return app.get(
        url_for("{}_resource.read".format(dataset["type"]), id=dataset["name"],
                resource_id=resource["id"]),
        headers=headers or {})


CONSENT = "This view loads content from pages.example.com."


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckan.views.default_views", "")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
class TestConsentGate:
    def test_off_by_default(self, app):
        response = _privacy_page(app)
        assert CONSENT not in response.body
        assert "<iframe" in response.body
        assert {"Save-Data", "Sec-GPC"} <= set(
            v.strip() for v in response.headers.get("Vary", "").split(","))

    @pytest.mark.ckan_config("ckanext.webpageviewplus.consent_gate", "true")
    def test_site_setting(self, app):
        body = _privacy_page(app).body
        assert CONSENT in body
        assert 'data-webpageviewplus-card data-reason="consent"' in body
        # Nothing is requested from the host before consent.
        stage = body[body.index("<template data-webpageviewplus-stage>"):]
        assert body.count("<iframe") == 1 and stage.index("<iframe") < stage.index("</template>")

    def test_per_view(self, app):
        assert CONSENT in _privacy_page(app, {"consent_gate": "true"}).body

    def test_global_privacy_control(self, app):
        assert CONSENT in _privacy_page(app, headers={"Sec-GPC": "1"}).body

    @pytest.mark.ckan_config("ckanext.webpageviewplus.privacy_profile", "eu")
    @pytest.mark.parametrize("preset", ["strict", "interactive", "external"])
    def test_eu_profile_gates_every_third_party_frame(self, app, content_origin, preset):
        assert CONSENT in _privacy_page(app, {"preset": preset}).body

    @pytest.mark.ckan_config("ckanext.webpageviewplus.consent_gate", "true")
    def test_never_for_ckans_own_pages(self, app):
        from ckan.plugins.toolkit import config
        # The configured site URL: CI's ckan-dev image overrides test.ini's.
        body = _privacy_page(app, headers={"Sec-GPC": "1"},
                             url=config.get("ckan.site_url").rstrip("/") + "/page.html").body
        assert "data-webpageviewplus-card" not in body

    @pytest.mark.ckan_config("ckanext.webpageviewplus.privacy_policy_url",
                             "https://data.example.org/privacy")
    def test_card_explains_and_offers_always(self, app):
        html = BeautifulSoup(_privacy_page(app, {"consent_gate": "true"}).body, "html.parser")
        card = html.select_one("[data-webpageviewplus-card]")
        assert card["data-host"] == "pages.example.com"
        assert not card.has_attr("data-save-data")
        assert "may recognise you if you are signed in there" in card.get_text()
        assert card.find("a", href="https://data.example.org/privacy")
        always = card.select_one('[data-webpageviewplus-load="always"]')
        assert always.get_text(strip=True) == "Always load from pages.example.com"
        note = html.select_one("[data-webpageviewplus-remembered]")
        assert note["data-webpageviewplus-remembered"] == "pages.example.com"
        assert note.has_attr("hidden") and note.select_one("[data-webpageviewplus-forget]")

    def test_save_data_marked_on_a_consent_card(self, app):
        html = BeautifulSoup(_privacy_page(app, {"consent_gate": "true"},
                                           headers={"Save-Data": "on"}).body, "html.parser")
        assert html.select_one("[data-webpageviewplus-card]")["data-save-data"] == "on"

    def test_save_data_card_has_no_always(self, app):
        html = BeautifulSoup(_privacy_page(app, headers={"Save-Data": "on"}).body, "html.parser")
        card = html.select_one("[data-webpageviewplus-card]")
        assert card["data-reason"] == "save-data" and not card.has_attr("data-host")
        assert not html.select('[data-webpageviewplus-load="always"]')
        assert not html.select("[data-webpageviewplus-remembered]")


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.ckan_config("ckan.views.default_views", "")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
def test_render_event_has_no_viewer_details(app, events_log, caplog):
    _privacy_page(app, {"preset": "strict"}, headers={"User-Agent": "probe-agent"})
    records = [e for e in events_log() if e["event"] == "view_rendered"]
    assert records and records[-1]["preset"] == "strict"
    assert set(records[-1]) == {"event", "preset", "requested_preset", "notices", "endpoint"}
    assert "probe-agent" not in caplog.text and "127.0.0.1" not in caplog.text


def test_render_event_logged_at_debug(events_log):
    # One per page view: at INFO, CKAN's default logging would log them all.
    import logging
    from ckanext.webpageviewplus import events

    levels = []
    handler = logging.Handler()
    handler.emit = lambda record: levels.append((record.getMessage().split()[0], record.levelno))
    events.log.addHandler(handler)
    try:
        events.emit("view_rendered", preset="strict")
        events.emit("frame_refused", reason="x")
    finally:
        events.log.removeHandler(handler)
    assert levels == [("view_rendered", logging.DEBUG), ("frame_refused", logging.INFO)]


def test_unknown_privacy_profile_stops_startup(monkeypatch):
    from ckan.exceptions import CkanConfigurationException
    from ckanext.webpageviewplus import settings

    real_get = settings._get
    monkeypatch.setattr(
        settings, "_get", lambda key: "us" if key == "privacy_profile" else real_get(key)
    )
    with pytest.raises(CkanConfigurationException, match="privacy_profile"):
        settings.check()


@pytest.mark.ckan_config("ckan.plugins", "webpage_view_plus")
@pytest.mark.usefixtures("non_clean_db", "with_plugins")
class TestUploadTheContentOriginCantServe:
    """A cloud storage extension on CKAN 2.10/2.11 with a content origin: the
    upload stays on CKAN's origin, so data-schematic runs as interactive
    rather than failing the same-origin rule as strict."""

    @pytest.fixture(autouse=True)
    def unreadable(self, content_origin, monkeypatch):
        from ckanext.webpageviewplus import content
        monkeypatch.setattr(content, "_readable_uploader", lambda resource: None)

    def test_data_schematic_saves(self):
        resource = factories.Resource(url_type="upload", url="schematic.html")
        view = _view(factories.Sysadmin(), resource["id"], preset="data-schematic")
        assert view["preset"] == "data-schematic"

    def test_renders_as_interactive(self):
        resource = factories.Resource(url_type="upload", url="schematic.html")
        variables = WebpageviewplusPlugin().setup_template_variables(
            {}, {"resource_view": {"preset": "data-schematic"}, "resource": resource})
        built = variables["frame"]
        assert (built.preset, built.notices) == ("interactive", ["degraded"])
        assert "allow-same-origin" not in built.sandbox.split()
        assert variables["upload_not_served"]

    def test_form_says_why(self, app):
        sysadmin = factories.SysadminWithToken()
        dataset = factories.Dataset()
        resource = factories.Resource(
            package_id=dataset["id"], url_type="upload", url="schematic.html")
        view = _view(sysadmin, resource["id"], preset="data-schematic")
        url = url_for(
            "{}_resource.edit_view".format(dataset["type"]),
            id=dataset["name"], resource_id=resource["id"], view_id=view["id"])
        body = app.get(url, headers={"Authorization": sysadmin["token"]}).body
        assert "the separate domain for uploads can't serve it from" in body
        assert "which this site doesn't have yet" not in body
        assert "Maps work only in Data Schematics made with qsv 29.0.0 or later." in body
