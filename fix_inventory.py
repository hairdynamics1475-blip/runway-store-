#!/usr/bin/env python3
"""
Fix Shopify Collective inventory issues for Google Merchant Center.
- Set inventory_policy = "continue" on all variants where it's "deny"
- Set inventory_quantity = 99 on all variants where it's 0 or null
"""

import json
import time
import urllib.request
import urllib.error

SHOP = "runwayblowoutloungeramsey.myshopify.com"
TOKEN = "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"
API_VERSION = "2024-01"
BASE_URL = f"https://{SHOP}/admin/api/{API_VERSION}"

HEADERS = {
    "X-Shopify-Access-Token": TOKEN,
    "Content-Type": "application/json",
}


def shopify_request(method, path, payload=None):
    url = BASE_URL + path
    data = json.dumps(payload).encode() if payload else None
    req = urllib.request.Request(url, data=data, headers=HEADERS, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"  HTTP {e.code} on {method} {path}: {body[:300]}")
        return None


def get_all_products():
    products = []
    url = f"/products.json?limit=250&fields=id,title,variants"
    while url:
        result = shopify_request("GET", url)
        if not result:
            break
        batch = result.get("products", [])
        products.extend(batch)
        print(f"  Fetched {len(products)} products so far...")
        # Check for next page via Link header — urllib doesn't expose headers easily,
        # so we check if we got a full page (250) and paginate via since_id
        if len(batch) < 250:
            break
        last_id = batch[-1]["id"]
        url = f"/products.json?limit=250&fields=id,title,variants&since_id={last_id}"
        time.sleep(0.5)  # gentle rate limiting
    return products


def get_locations():
    result = shopify_request("GET", "/locations.json")
    if result:
        return result.get("locations", [])
    return []


def get_inventory_levels(inventory_item_id):
    result = shopify_request("GET", f"/inventory_levels.json?inventory_item_ids={inventory_item_id}")
    if result:
        return result.get("inventory_levels", [])
    return []


def set_inventory_level(inventory_item_id, location_id, quantity):
    # Shopify expects a flat body (not nested) for inventory_levels/set
    payload = {
        "location_id": location_id,
        "inventory_item_id": inventory_item_id,
        "available": quantity,
    }
    return shopify_request("POST", "/inventory_levels/set.json", payload)


def update_variant_policy(variant_id, policy):
    payload = {"variant": {"id": variant_id, "inventory_policy": policy}}
    return shopify_request("PUT", f"/variants/{variant_id}.json", payload)


def main():
    print("=" * 60)
    print("Shopify Inventory Fix — Google Merchant Center")
    print("=" * 60)

    # 1. Get locations
    print("\n[1] Fetching store locations...")
    locations = get_locations()
    if not locations:
        print("ERROR: No locations found. Cannot update inventory levels.")
        return
    primary_location = locations[0]
    print(f"  Primary location: {primary_location['name']} (ID: {primary_location['id']})")
    location_id = primary_location["id"]

    # 2. Fetch all products
    print("\n[2] Fetching all products...")
    products = get_all_products()
    print(f"  Total products fetched: {len(products)}")

    # 3. Process variants
    print("\n[3] Processing variants...")

    policy_updated = []       # list of (product_title, variant_id, old_policy)
    qty_updated = []          # list of (product_title, variant_id, old_qty)
    policy_errors = []
    qty_errors = []

    for product in products:
        title = product.get("title", f"ID:{product['id']}")
        variants = product.get("variants", [])
        for variant in variants:
            vid = variant["id"]
            inv_item_id = variant.get("inventory_item_id")
            policy = variant.get("inventory_policy", "")
            qty = variant.get("inventory_quantity")

            # --- Fix inventory_policy ---
            if policy == "deny":
                print(f"  Updating policy: '{title}' variant {vid} (deny → continue)")
                result = update_variant_policy(vid, "continue")
                if result and result.get("variant"):
                    policy_updated.append({
                        "product": title,
                        "variant_id": vid,
                        "old_policy": "deny",
                        "new_policy": "continue",
                    })
                else:
                    policy_errors.append({"product": title, "variant_id": vid})
                time.sleep(0.3)

            # --- Fix inventory_quantity ---
            if (qty is None or qty == 0) and inv_item_id:
                print(f"  Updating qty: '{title}' variant {vid} (qty={qty} → 99)")
                # Get current inventory levels to find location
                levels = get_inventory_levels(inv_item_id)
                time.sleep(0.2)

                if levels:
                    loc_id = levels[0]["location_id"]
                else:
                    loc_id = location_id  # fallback to primary

                result = set_inventory_level(inv_item_id, loc_id, 99)
                if result and result.get("inventory_level"):
                    qty_updated.append({
                        "product": title,
                        "variant_id": vid,
                        "inventory_item_id": inv_item_id,
                        "old_qty": qty,
                        "new_qty": 99,
                    })
                else:
                    qty_errors.append({"product": title, "variant_id": vid})
                time.sleep(0.3)

    # 4. Summary
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"\nTotal products scanned:          {len(products)}")
    print(f"Variants with policy updated:    {len(policy_updated)}")
    print(f"Variants with qty updated:       {len(qty_updated)}")
    print(f"Policy update errors:            {len(policy_errors)}")
    print(f"Qty update errors:               {len(qty_errors)}")

    if policy_updated:
        print(f"\n--- Policy Changes (deny → continue) [{len(policy_updated)}] ---")
        for item in policy_updated:
            print(f"  Product: {item['product']}  |  Variant ID: {item['variant_id']}")

    if qty_updated:
        print(f"\n--- Qty Changes (0/null → 99) [{len(qty_updated)}] ---")
        for item in qty_updated:
            print(f"  Product: {item['product']}  |  Variant ID: {item['variant_id']}  |  Was: {item['old_qty']}")

    if policy_errors:
        print(f"\n--- Policy Update Errors [{len(policy_errors)}] ---")
        for item in policy_errors:
            print(f"  Product: {item['product']}  |  Variant ID: {item['variant_id']}")

    if qty_errors:
        print(f"\n--- Qty Update Errors [{len(qty_errors)}] ---")
        for item in qty_errors:
            print(f"  Product: {item['product']}  |  Variant ID: {item['variant_id']}")

    print("\nDone.")


if __name__ == "__main__":
    main()
