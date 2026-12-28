"""Make the example of a shared link from the real page: website/t/acme-demo/index.html

    python scripts/build_link_example.py

The example is the page of a real link (``website/t/app/index.html``) with files of a made-up
company next to it. Only the lines below differ, so the two cannot drift apart
(``tests/test_link_example.py``). The files, ``trust.json`` and ``witness.json`` come out of the
real approvals server: ``scripts/link_example.py`` in the private repository.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "website" / "t" / "app" / "index.html"
EXAMPLE = ROOT / "website" / "t" / "acme-demo" / "index.html"

#: (what the page of a real link says, what the example says instead)
DIFFERENT = (
    ('<html lang="en" data-theme="dark">', '<html lang="en" data-theme="dark" data-example="/t/acme-demo/">'),
    ("<title>AI records shared with you | EPI Cloud</title>", "<title>Example of a shared link | EPI Cloud</title>"),
    (
        "A company shares signed records of its AI with you. See who decided what and when, and let your own browser check every file.",
        "What your customer or auditor sees when you send them a link from EPI Cloud: a made-up company, real signed files, real checks.",
    ),
    ('href="https://epilabs.org/t/app"', 'href="https://epilabs.org/t/acme-demo/"'),
    (
        '      <section class="z-center trust-main rx">\n',
        '      <section class="z-center trust-main rx">\n'
        '        <p class="rx-example"><strong>Example.</strong> This is what your customer or auditor sees. The company, the people, '
        "the claims and the times are made up, and the witness&rsquo;s lines were made for this page. The signatures are real, "
        "and so is every check that runs here.</p>\n",
    ),
    (
        "<li>The company sees that this link was opened and files were checked. It does not see who did it.</li>",
        "<li>On a real link, the company sees that it was opened and files were checked, not who did it. This example reports nothing.</li>",
    ),
    (
        'Do you use AI from other companies too? Ask them for a link like this one. <a href="/cloud">See what they need for it</a>',
        'Do you want to send a link like this one? <a href="/cloud">See how EPI Cloud works</a>',
    ),
    # The example reports nothing, so it must not ask cloud.epilabs.org who is signed in.
    ('  <script src="/js/auth-ui.js?v=5"></script>\n', ''),
)


def example(page: str) -> str:
    for real, made_up in DIFFERENT:
        if page.count(real) != 1:
            raise SystemExit(f"{PAGE.name} must say this exactly once: {real!r}")
        page = page.replace(real, made_up)
    return page


def main() -> int:
    EXAMPLE.write_text(example(PAGE.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    print(f"wrote {EXAMPLE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
