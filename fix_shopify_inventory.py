"""
Fix Shopify Collective inventory for Google Merchant Center.

Actions:
  1. Pull all products (paginated)
  2. Set inventory_policy = "continue" on any variant with "deny"
  3. Set inventory_quantity = 99 on any variant with 0 or null quantity
  4. Print a full summary
"""

import requests
import time
import json

SHOP   = "runwayblowoutloungeramsey.myshopify.com"
TOKEN  = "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"
API_V  = "2024-01"
BASE   = f"https://{SHOP}/admin/api/{API_V}"

HEADERS = {
    "X-Shopify-Access-Token": TOKEN,
    "Content-Type": "application/json",
}

# ---------- helpers ----------------------------------------------------------

def api_get(url, params=None):
    for attempt in range(5):
        r = requests.get(url, headers=HEADERS, params=params, timeout=30)
        if r.status_code == 429:
            retry = int(r.headers.get("Retry-After", 2))
            print(f"  [rate-limit] waiting {retry}s …")
            time.sleep(retry)
            continue
        r.raise_for_status()
        return r
    raise RuntimeError(f"GET {url} failed after retries")

def api_put(url, payload):
    for attempt in range(5):
        r = requests.put(url, headers=HEADERS, json=payload, timeout=30)
        if r.status_code == 429:
            retry = int(r.headers.get("Retry-After", 2))
            print(f"  [rate-limit] waiting {retry}s …")
            time.sleep(retry)
            continue
        r.raise_for_status()
        return r
    raise RuntimeError(f"PUT {url} failed after retries")

def api_post(url, payload):
    for attempt in range(5):
        r = requests.post(url, headers=HEADERS, json=payload, timeout=30)
        if r.status_code == 429:
            retry = int(r.headers.get("Retry-After", 2))
            print(f"  [rate-limit] waiting {retry}s …")
            time.sleep(retry)
            continue
        r.raise_for_status()
        return r
    raise RuntimeError(f"POST {url} failed after retries")


def parse_next_link(link_header):
    """Extract the 'next' URL from a Link header."""
    if not link_header:
        return None
    for part in link_header.split(","):
        part = part.strip()
        if 'rel="next"' in part:
            return part.split(";")[0].strip().strip("<>")
    return None


def get_all_products():
    """Fetch every product (handles cursor-based pagination)."""
    products = []
    url = f"{BASE}/products.json"
    params = {"limit": 250, "fields": "id,title,variants"}
    while url:
        r = api_get(url, params=params)
        batch = r.json().get("products", [])
        products.extend(batch)
        url = parse_next_link(r.headers.get("Link", ""))
        params = None           # params encoded in the next-page URL already
        time.sleep(0.5)
    return products


def get_location_id():
    """Return the primary location id for this shop."""
    r = api_get(f"{BASE}/locations.json")
    locs = r.json().get("locations", [])
    if not locs:
        raise RuntimeError("No locations found on this shop.")
    return locs[0]["id"]


def set_inventory(inventory_item_id, location_id, qty):
    payload = {
        "inventory_item_id": inventory_item_id,
        "location_id":       location_id,
        "available":         qty,
    }
    api_post(f"{BASE}/inventory_levels/set.json", payload)


# ---------- main -------------------------------------------------------------

def main():
    print("=" * 60)
    print("Shopify Inventory Fix — Google Merchant Center")
    print("=" * 60)

    # 1. Fetch location
    print("\n[1] Fetching shop location …")
    location_id = get_location_id()
    print(f"    Primary location id: {location_id}")

    # 2. Fetch all products
    print("\n[2] Fetching all products …")
    products = get_all_products()
    print(f"    Found {len(products)} products")

    # 3. Process variants
    print("\n[3] Scanning variants and applying fixes …\n")

    policy_changes   = []   # (product_title, variant_title, old_policy)
    inventory_changes = []  # (product_title, variant_title, old_qty)
    errors           = []

    products_with_changes = set()

    for product in products:
        pid   = product["id"]
        ptitle = product["title"]

        for variant in product.get("variants", []):
            vid      = variant["id"]
            vtitle   = variant.get("title", "Default Title")
            policy   = variant.get("inventory_policy")
            qty      = variant.get("inventory_quantity")
            inv_item = variant.get("inventory_item_id")

            made_change = False

            # --- fix inventory_policy ---
            if policy == "deny":
                try:
                    api_put(
                        f"{BASE}/variants/{vid}.json",
                        {"variant": {"id": vid, "inventory_policy": "continue"}},
                    )
                    policy_changes.append((ptitle, vtitle, "deny"))
                    made_change = True
                    print(f"  [policy] {ptitle} / {vtitle}: deny → continue")
                except Exception as e:
                    errors.append(f"policy update failed for variant {vid}: {e}")
                time.sleep(0.3)

            # --- fix inventory_quantity ---
            if qty is None or qty == 0:
                if inv_item:
                    try:
                        set_inventory(inv_item, location_id, 99)
                        inventory_changes.append((ptitle, vtitle, qty))
                        made_change = True
                        print(f"  [qty]    {ptitle} / {vtitle}: {qty} → 99")
                    except Exception as e:
                        errors.append(f"inventory set failed for item {inv_item}: {e}")
                    time.sleep(0.3)

            if made_change:
                products_with_changes.add(pid)

    # 4 & 5. Summary
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"  Total products fetched       : {len(products)}")
    print(f"  Products with changes        : {len(products_with_changes)}")
    print(f"  Variants policy deny→continue: {len(policy_changes)}")
    print(f"  Variants qty set to 99       : {len(inventory_changes)}")
    if errors:
        print(f"\n  ERRORS ({len(errors)}):")
        for e in errors:
            print(f"    - {e}")

    if policy_changes:
        print("\n  Policy changes:")
        for pt, vt, old in policy_changes:
            print(f"    • {pt} / {vt}  [{old} → continue]")

    if inventory_changes:
        print("\n  Inventory quantity changes:")
        for pt, vt, old in inventory_changes:
            display_old = old if old is not None else "null"
            print(f"    • {pt} / {vt}  [{display_old} → 99]")

    print("\nDone.")


if __name__ == "__main__":
    main()
