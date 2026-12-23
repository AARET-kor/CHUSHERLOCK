"""A stand-in for the Chrome Hearts storefront."""
import json

from chmonitor.site import FetchError


def variation(pid, name, online=True, sizes=None, cat="hoodie"):
    sizes = sizes or {}
    return {"product": {
        "id": pid, "productName": name, "online": online, "available": any(sizes.values()),
        "masterProductId": pid, "primaryCategory": cat, "selectedProductUrl": f"/{cat}/x/{pid}.html?dwvar=1",
        "price": {"sales": {"decimalPrice": "1450.00"}}, "images": {"large": [{"url": "https://img/x.png"}]},
        "variationAttributes": [{"id": "size", "values": [
            {"id": sid, "displayValue": lab, "selectable": ok} for sid, (lab, ok) in sizes.items()]}]}}


def tile(pid, name="X", cat="Socks"):
    return (f'<span class="product-metadata d-none" data-pid="{pid}" data-name="{name}" data-price="255.00" '
            f'data-category="{cat}"></span><a href="/socks/x/{pid}.html">x</a>')


class FakeCH:
    def __init__(self, grid, variations):
        self.grid, self.variations = grid, variations

    def get(self, url):
        if "Search-UpdateGrid" in url:
            return self.grid if "cgid=root" in url and "start=0" in url else ""
        if "Product-Variation" in url:
            pid = url.split("pid=")[1].split("&")[0]
            if pid in self.variations:
                return json.dumps(self.variations[pid])
            raise FetchError(url, 500, "Internal Server Error")
        return ""
