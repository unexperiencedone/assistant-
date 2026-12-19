"""Social apps: each one can be read for context, and posted to after the owner's yes (docs/social.md).

    platforms.py   the table: where each app is read, written and signed in to, and its limits
    post.py        one approved post: an API where there is one, else the app's own composer
    service.py     what is switched on, the quiet background reading, the drafts

Reddit ended its feeds and stopped giving out API keys in late 2026, and X, Facebook and
Threads never had a free road for one person. So the common road is the owner's own
signed-in Chrome, through Nova's extension, and never any other browser.
"""

from .service import SocialService

__all__ = ["SocialService"]
