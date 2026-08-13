import asyncio
import base64
import os
import nodriver as uc
from bs4 import BeautifulSoup
from project import logger


def run_sync(coro):
    """Utility to run an async coroutine synchronously in any thread environment."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    if loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    if loop.is_running():
        # Handle cases where an event loop is already running in current thread
        import nest_asyncio

        nest_asyncio.apply()
        return loop.run_until_complete(coro)
    else:
        return loop.run_until_complete(coro)


class ElementAdapter:
    """Adapter for nodriver elements to match expected Selenium/BS4 attributes."""

    def __init__(self, element, page):
        self.element = element
        self.page = page

    async def get_attribute_async(self, attr_name):
        if attr_name == "outerHTML":
            return await self.element.get_html()
        val = await self.element.get_attribute(attr_name)
        return val

    def get_attribute(self, attr_name):
        return run_sync(self.get_attribute_async(attr_name))

    @property
    def text(self):
        return getattr(self.element, "text", "")

    @property
    def screenshot_as_base64(self):
        async def _screenshot():
            raw_bytes = await self.element.save_screenshot(raw=True)
            return base64.b64encode(raw_bytes).decode("utf-8")

        return run_sync(_screenshot())


class MZDriver:
    """Nodriver wrapper simulating SeleniumBase API for ManagerZone tasks."""

    def __init__(self, headless=True, uc=True, servername=None, port=None):
        self.headless = headless
        self.browser = None
        self.page = None

    async def __aenter__(self):
        args = [
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
        ]
        self.browser = await uc.start(
            headless=self.headless,
            sandbox=False,
            browser_args=args,
        )
        self.page = self.browser.main_tab
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.browser:
            try:
                self.browser.stop()
            except Exception:
                pass

    async def open(self, url):
        await self.page.get(url)

    async def _find_raw(self, selector, timeout=10):
        if (
            selector.startswith("/")
            or selector.startswith("//")
            or selector.startswith("(")
        ):
            return await self.page.find(selector, timeout=timeout)
        else:
            return await self.page.select(selector, timeout=timeout)

    async def click(self, selector, timeout=10):
        try:
            el = await self._find_raw(selector, timeout=timeout)
            if el:
                await el.click()
                return
        except Exception:
            pass

        # Fallback to JS click if CDP click fails
        await self.page.evaluate(
            f"""
            (function() {{
                var el = document.querySelector('{selector}');
                if (!el && ('{selector}'.startswith('/') || '{selector}'.startswith('//'))) {{
                    el = document.evaluate('{selector}', document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
                }}
                if (el) el.click();
            }})()
            """
        )

    async def click_xpath(self, xpath, timeout=10):
        await self.click(xpath, timeout=timeout)

    async def type(self, selector, text, timeout=10):
        el = await self._find_raw(selector, timeout=timeout)
        if el:
            await el.send_keys(text)

    async def wait_for_element(self, selector, timeout=10):
        return await self._find_raw(selector, timeout=timeout)

    async def wait_for_element_visible(self, selector, timeout=10):
        return await self.wait_for_element(selector, timeout=timeout)

    async def get_text(self, selector, timeout=10):
        el = await self._find_raw(selector, timeout=timeout)
        if el:
            return el.text
        return ""

    async def get_attribute(self, selector, attribute_name, timeout=10):
        el = await self._find_raw(selector, timeout=timeout)
        if el:
            if attribute_name == "outerHTML":
                return await el.get_html()
            return await el.get_attribute(attribute_name)
        return None

    async def select_option_by_value(self, selector, value):
        is_xpath = (
            selector.startswith("/")
            or selector.startswith("//")
            or selector.startswith("(")
        )
        if is_xpath:
            js = f"""
            (function() {{
                var el = document.evaluate('{selector}', document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
                if (el) {{
                    el.value = '{value}';
                    el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                }}
            }})()
            """
        else:
            js = f"""
            (function() {{
                var el = document.querySelector('{selector}');
                if (el) {{
                    el.value = '{value}';
                    el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                }}
            }})()
            """
        await self.page.evaluate(js)

    async def find_element(self, selector, timeout=10):
        el = await self._find_raw(selector, timeout=timeout)
        if el:
            return ElementAdapter(el, self.page)
        return None

    async def get_element(self, selector, timeout=10):
        return await self.find_element(selector, timeout=timeout)

    async def get(self, selector, timeout=10):
        return await self.find_element(selector, timeout=timeout)

    async def execute_script(self, script):
        return await self.page.evaluate(script)

    async def get_cookies(self):
        cookies = await self.browser.cookies.get_all()
        res = []
        for c in cookies:
            res.append(
                {
                    "name": getattr(
                        c, "name", c.get("name") if isinstance(c, dict) else ""
                    ),
                    "value": getattr(
                        c, "value", c.get("value") if isinstance(c, dict) else ""
                    ),
                    "domain": getattr(
                        c, "domain", c.get("domain") if isinstance(c, dict) else ""
                    ),
                    "path": getattr(
                        c, "path", c.get("path") if isinstance(c, dict) else ""
                    ),
                }
            )
        return res
