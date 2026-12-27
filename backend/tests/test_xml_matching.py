from __future__ import annotations

import io
from pathlib import Path

from app.description_matcher import (
    CatalogMatchContext,
    load_dictionary,
    match_catalog_to_supplier_items,
    search_unmatched_supplier_items,
)
from app.xml_feeds import parse_xml_feed


def test_parse_syntech_xml() -> None:
    xml = b"""<?xml version="1.0"?>
    <syntechstock>
      <stock>
        <product>
          <sku>HD101-10115</sku>
          <name>UGREEN HD101-10115 HDMI 4K Cable Male to Male 1m - Black</name>
          <price>99.00</price>
          <cptstock>2</cptstock>
          <jhbstock>5</jhbstock>
          <dbnstock>1</dbnstock>
          <nextshipmenteta>2026-12-15</nextshipmenteta>
          <url>https://www.syntech.co.za/p/hd101</url>
        </product>
      </stock>
    </syntechstock>"""
    supplier, items = parse_xml_feed(io.BytesIO(xml), "feedhandler.php.xml")
    assert supplier == "Syntech"
    assert len(items) == 1
    assert items[0]["sku"] == "HD101-10115"
    assert items[0]["stockQty"] == 8
    assert items[0]["stockBreakdown"] == "CPT: 2, JHB: 5, DBN: 1"
    assert items[0]["price"] == 99.0


def test_parse_pinnacle_rct_and_asbis_xml() -> None:
    pinnacle_xml = b"""<Pinnacle>
      <PTH_XaltPL_Feed_SPMRH001>
        <StockCode>LS1005G</StockCode>
        <Brand>TP-Link</Brand>
        <ProdName>TP-Link 5 Port Gigabit Switch</ProdName>
        <ProdPriceExclVAT>195.50</ProdPriceExclVAT>
        <ProdQty>12</ProdQty>
        <ProdExternalURL>https://www.pinnacle.co.za/ls1005g</ProdExternalURL>
      </PTH_XaltPL_Feed_SPMRH001>
    </Pinnacle>"""
    sup_p, items_p = parse_xml_feed(io.BytesIO(pinnacle_xml), "www.pinnacle.co.za.xml")
    assert sup_p == "Pinnacle"
    assert items_p[0]["stockQty"] == 12
    assert items_p[0]["price"] == 195.5

    rct_xml = b"""<CollectionOfProductDto>
      <Value>
        <ProductDto>
          <Code>TP LS1005</Code>
          <Title>TP-Link LiteWave 5-Port Fast Ethernet Desktop Switch</Title>
          <SellingPrice>120.00</SellingPrice>
          <OnHand>0</OnHand>
          <ProductLine>TP-Link</ProductLine>
          <VendorCode>LS1005</VendorCode>
        </ProductDto>
      </Value>
    </CollectionOfProductDto>"""
    sup_r, items_r = parse_xml_feed(io.BytesIO(rct_xml), "Products.xml")
    assert sup_r == "Rectron"
    assert items_r[0]["stockQty"] == 0
    assert items_r[0]["vendorCode"] == "LS1005"

    asbis_xml = b"""<ProductCatalog>
      <Product>
        <ProductCode>MHFF4ZE/A</ProductCode>
        <Vendor>APPLE</Vendor>
        <ProductDescription>13-inch MacBook Neo A18 Pro 8GB 256GB</ProductDescription>
        <ProductCard>https://content.it4profit.com/item</ProductCard>
      </Product>
      <Product>
        <ProductCode>MHFF4ZE/B</ProductCode>
        <Vendor>APPLE</Vendor>
        <ProductDescription>13-inch MacBook Neo With Price &amp; Stock</ProductDescription>
        <MY_PRICE>14500.00</MY_PRICE>
        <AVAIL>5</AVAIL>
      </Product>
    </ProductCatalog>"""
    sup_a, items_a = parse_xml_feed(io.BytesIO(asbis_xml), "itemList.xml")
    assert sup_a == "Asbis"
    assert items_a[0]["stockQty"] is None
    assert items_a[0]["price"] is None
    assert items_a[1]["stockQty"] == 5
    assert items_a[1]["price"] == 14500.0


def test_parse_asbis_price_avail_xml() -> None:
    price_avail_xml = b"""<CONTENT>
      <COMP_CODE>739</COMP_CODE>
      <PRICES>
        <PRICE>
          <WIC>ZAFN17V2C4WH128</WIC>
          <DESCRIPTION>THOMSON laptop Neo N-17</DESCRIPTION>
          <VENDOR_NAME>THOMSON</VENDOR_NAME>
          <GROUP_NAME>PC Notebook Consumer</GROUP_NAME>
          <AVAIL>0</AVAIL>
          <RETAIL_PRICE>5499.00</RETAIL_PRICE>
          <MY_PRICE>3999.00</MY_PRICE>
          <WARRANTYTERM>12</WARRANTYTERM>
          <SMALL_IMAGE>https://content.it4profit.com/pimg/item1.png</SMALL_IMAGE>
          <PRODUCT_CARD>https://content.it4profit.com/itshop/itemcard_cs.jsp?ITEM=1&amp;THEME=asbis&amp;LANG=en</PRODUCT_CARD>
          <EAN>3663792033464</EAN>
        </PRICE>
        <PRICE>
          <WIC>WAVE-MLO5</WIC>
          <DESCRIPTION>UBIQUITI Wave MLO5</DESCRIPTION>
          <VENDOR_NAME>UBIQUITI</VENDOR_NAME>
          <GROUP_NAME>Networking - Accessories</GROUP_NAME>
          <AVAIL>14</AVAIL>
          <RETAIL_PRICE>9399.00</RETAIL_PRICE>
          <MY_PRICE>6895.00</MY_PRICE>
          <WARRANTYTERM>12</WARRANTYTERM>
          <EAN>0</EAN>
        </PRICE>
        <PRICE>
          <WIC>UVC-AI-PRO</WIC>
          <DESCRIPTION>Ubiquiti UVC-AI-Pro Camera</DESCRIPTION>
          <VENDOR_NAME>UBIQUITI</VENDOR_NAME>
          <GROUP_NAME>IP Camera</GROUP_NAME>
          <AVAIL>20+</AVAIL>
          <RETAIL_PRICE>12099.00</RETAIL_PRICE>
          <WARRANTYTERM>24</WARRANTYTERM>
          <EAN></EAN>
        </PRICE>
      </PRICES>
    </CONTENT>"""

    sup, items = parse_xml_feed(io.BytesIO(price_avail_xml), "PriceAvail.xml.xml")
    assert sup == "Asbis"
    assert len(items) == 3

    assert items[0]["supplierName"] == "Asbis"
    assert items[0]["sku"] == "ZAFN17V2C4WH128"
    assert items[0]["vendorCode"] == "ZAFN17V2C4WH128"
    assert items[0]["brand"] == "THOMSON"
    assert items[0]["category"] == "PC Notebook Consumer"
    assert items[0]["stockQty"] == 0
    assert items[0]["price"] == 3999.0
    assert items[0]["barcode"] == "3663792033464"
    assert items[0]["warranty"] == 12
    assert items[0]["imageUrl"] == "https://content.it4profit.com/pimg/item1.png"
    assert items[0]["url"] == "https://content.it4profit.com/itshop/itemcard_cs.jsp?ITEM=1&THEME=asbis&LANG=en"

    assert items[1]["stockQty"] == 14
    assert items[1]["price"] == 6895.0
    assert items[1]["barcode"] is None

    assert items[2]["stockQty"] == 20
    assert items[2]["price"] == 12099.0  # fallback to RETAIL_PRICE
    assert items[2]["barcode"] is None
    assert items[2]["warranty"] == 24

    # Also detect as Asbis when filename is generic
    sup_generic, items_generic = parse_xml_feed(io.BytesIO(price_avail_xml), "feed.xml")
    assert sup_generic == "Asbis"
    assert len(items_generic) == 3
    assert items_generic[2]["supplierName"] == "Asbis"


def test_cross_catalog_matching_exact_ugreen_apple_and_fuzzy() -> None:
    config = load_dictionary()
    catalog = [
        {
            "itemNo": "UG-HDMI-10115",
            "description": "HDMI M TO M 1 METER UGREEN",
            "supplier": "SYNTECH",
            "cost": 120.0,
        },
        {
            "itemNo": "ZAMHFF4ZEA",
            "description": "13-INCH MACBOOK NEO A18 PRO 8GB 256GB",
            "supplier": "ASBIS AFRICA (PTY) LTD",
            "cost": 15000.0,
        },
        {
            "itemNo": "HSC404U26Z1-4GB",
            "description": "DK DDR4 4GB 2666MHZ HIKSEMI",
            "supplier": "SYNTECH",
            "cost": 250.0,
        },
        {
            "itemNo": "TL-LS1005G",
            "description": "05 PORT GIGABIT SWITCH TP-LINK",
            "supplier": "PINNACLE MICRO",
            "cost": 220.0,
        },
    ]
    supplier_items = [
        {
            "supplierName": "Syntech",
            "sku": "HD101-10115",
            "vendorCode": "HD101-10115",
            "brand": None,
            "description": "UGREEN HD101-10115 HDMI 4K Cable Male to Male 1m - Black",
            "price": 99.0,
            "stockQty": 8,
            "stockBreakdown": "CPT: 2, JHB: 5, DBN: 1",
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Asbis",
            "sku": "MHFF4ZE/A",
            "vendorCode": "MHFF4ZE/A",
            "brand": "APPLE",
            "description": "13-inch MacBook Neo A18 Pro 8GB 256GB",
            "price": None,
            "stockQty": None,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "HSC404U26Z1-4G",
            "vendorCode": "HSC404U26Z1-4G",
            "brand": None,
            "description": "Hiksemi Hiker 4GB DDR4 2666MHz Desktop Memory",
            "price": 210.0,
            "stockQty": 0,
            "stockBreakdown": "CPT: 0, JHB: 0, DBN: 0",
            "eta": "2026-12-20",
            "url": None,
        },
        {
            "supplierName": "Pinnacle",
            "sku": "TL-SG105E",
            "vendorCode": "TL-SG105E",
            "brand": "TP-Link",
            "description": "TP-Link 5 Port Gigabit Smart Switch",
            "price": 350.0,
            "stockQty": 10,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, config)

    assert len(catalog[0]["supplierMatches"]) == 1
    assert catalog[0]["supplierMatches"][0]["sku"] == "HD101-10115"
    assert catalog[0]["supplierMatches"][0]["priceRelation"] == "cheaper"

    assert len(catalog[1]["supplierMatches"]) == 1
    assert catalog[1]["supplierMatches"][0]["sku"] == "MHFF4ZE/A"

    assert len(catalog[2]["supplierMatches"]) == 1
    assert catalog[2]["supplierMatches"][0]["sku"] == "HSC404U26Z1-4G"
    assert catalog[2]["supplierMatches"][0]["stockQty"] == 0

    # TL-LS1005G (unmanaged) must NOT false-positive with TL-SG105E (smart switch)
    assert catalog[3]["supplierMatches"] == []


def test_cross_brand_alternatives_for_power_adapter() -> None:
    config = load_dictionary()
    catalog = [
        {
            "itemNo": "900097",
            "description": "65W TYPE-C POWER ADAPTER PORT",
            "supplier": "SYNTECH",
            "cost": 350.0,
        }
    ]
    supplier_items = [
        {
            "supplierName": "Syntech",
            "sku": "WX-WC105",
            "vendorCode": "WX-WC105",
            "brand": "WINX",
            "description": "WINX POWER Pro Type-C 65W GaN Wall Charger",
            "price": 273.0,
            "stockQty": 240,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "FSP065-A1MP3",
            "vendorCode": "FSP065-A1MP3",
            "brand": "FSP",
            "description": "FSP 65W PD 2-Prong USB Type-C Power Adapter",
            "price": 432.0,
            "stockQty": 78,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Rectron",
            "sku": "AOC-AG326UZD",
            "vendorCode": "AOC-AG326UZD",
            "brand": "AOC",
            "description": "AOC AG326UZD AGON 31.5 inch 4K OLED UHD 240Hz USB-C 65W Monitor",
            "price": 15999.0,
            "stockQty": 9,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Rectron",
            "sku": "LENOVO 40AW150BEU",
            "vendorCode": "40AW150BEU",
            "brand": "LENOVO",
            "description": "LENOVO Multi-port USB-C 150W GaN Charger Black 3 x USB-C port 140W Max C3 65W Max",
            "price": 1199.0,
            "stockQty": 5,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, config)
    matched_skus = {m["sku"]: m for m in catalog[0]["supplierMatches"]}
    assert "WX-WC105" in matched_skus
    assert matched_skus["WX-WC105"]["matchType"] == "alternative"
    assert matched_skus["WX-WC105"]["priceRelation"] == "cheaper"
    assert "FSP065-A1MP3" in matched_skus
    assert matched_skus["FSP065-A1MP3"]["matchType"] == "alternative"
    assert matched_skus["FSP065-A1MP3"]["priceRelation"] == "higher"
    assert "AOC-AG326UZD" not in matched_skus
    assert "LENOVO 40AW150BEU" not in matched_skus


def test_cross_brand_alternatives_block_connector_and_direction_mismatches() -> None:
    config = load_dictionary()
    catalog = [
        {
            "itemNo": "HD101-10129",
            "description": "HDMI 2M 4K CABLE UGREEN",
            "supplier": "SYNTECH",
            "cost": 150.0,
        },
        {
            "itemNo": "UG-HDMI-40253",
            "description": "HDMI TO VGA NO AUDIO UGREEN",
            "supplier": "SYNTECH",
            "cost": 150.0,
        },
    ]
    supplier_items = [
        {
            "supplierName": "Syntech",
            "sku": "DP101-10202",
            "vendorCode": "DP101-10202",
            "brand": "UGREEN",
            "description": "UGREEN DP101 DisplayPort to 4K HDMI Cable 2m",
            "price": 163.0,
            "stockQty": 134,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "GAPHVA",
            "vendorCode": "GAPHVA",
            "brand": "GIZZU",
            "description": "Gizzu 1080P HDMI to VGA Adapter with Audio",
            "price": 27.0,
            "stockQty": 300,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "GAPVHA",
            "vendorCode": "GAPVHA",
            "brand": "GIZZU",
            "description": "Gizzu 1080P VGA to HDMI Adapter with Audio",
            "price": 46.0,
            "stockQty": 256,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, config)
    assert catalog[0]["supplierMatches"] == []
    matched_vga = {m["sku"] for m in catalog[1]["supplierMatches"]}
    assert "GAPHVA" in matched_vga
    assert "GAPVHA" not in matched_vga


def test_cross_brand_alternatives_monitors_cables_ssds_and_flash_drives() -> None:
    config = load_dictionary()
    catalog = [
        {
            "itemNo": "SE2725HM",
            "description": '27" FHD 100HZ DELL MONITOR',
            "supplier": "PC WORX",
            "cost": 1889.97,
        },
        {
            "itemNo": "BNF-CAT6-0701K20",
            "description": "20M CAT 6 CABLE BENFEI ROUND",
            "supplier": "SYNTECH",
            "cost": 120.0,
        },
        {
            "itemNo": "LU202W032GG4",
            "description": "32GB USB2 TRANSMEMORY KIOXIA",
            "supplier": "SYNTECH",
            "cost": 80.0,
        },
        {
            "itemNo": "CT1000BX500SSD1",
            "description": '2.5" 1TB CRUCIAL BX500 SSD',
            "supplier": "SYNTECH",
            "cost": 950.0,
        },
    ]
    supplier_items = [
        {
            "supplierName": "Rectron",
            "sku": "AOC-27E40L",
            "vendorCode": "AOC-27E40L",
            "brand": "AOC",
            "description": "AOC-27E40L E40 Monitor|27 Inch|0.5ms MPRT|IPS|1920*1080 144Hz|300nits|HDMI+DP",
            "price": 1799.0,
            "stockQty": 12,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Pinnacle",
            "sku": "HP-27-QHD",
            "vendorCode": "HP-27-QHD",
            "brand": "HP",
            "description": 'HP 27" QHD 144Hz IPS Monitor',
            "price": 3200.0,
            "stockQty": 5,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Pinnacle",
            "sku": "LB-CAT6-20M",
            "vendorCode": "LB-CAT6-20M",
            "brand": "LINKBASIC",
            "description": "Linkbasic 20m Cat6 UTP Patch Lead Grey",
            "price": 95.0,
            "stockQty": 25,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "SD-32GB-FD",
            "vendorCode": "SD-32GB-FD",
            "brand": "SANDISK",
            "description": "SanDisk 32GB USB 2.0 Flash Drive Black",
            "price": 75.0,
            "stockQty": 40,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "SD-64GB-FD",
            "vendorCode": "SD-64GB-FD",
            "brand": "SANDISK",
            "description": "SanDisk 64GB USB 2.0 Flash Drive Black",
            "price": 110.0,
            "stockQty": 40,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "KIN-1TB-25",
            "vendorCode": "KIN-1TB-25",
            "brand": "KINGSTON",
            "description": "Kingston A400 2.5 inch 1TB SATA Solid State Drive 500MB/s",
            "price": 899.0,
            "stockQty": 15,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "KIN-500GB-25",
            "vendorCode": "KIN-500GB-25",
            "brand": "KINGSTON",
            "description": "Kingston A400 2.5 inch 500GB SATA Solid State Drive",
            "price": 599.0,
            "stockQty": 15,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, config)

    mon_skus = {m["sku"] for m in catalog[0]["supplierMatches"]}
    assert "AOC-27E40L" in mon_skus
    assert "HP-27-QHD" not in mon_skus

    cab_skus = {m["sku"] for m in catalog[1]["supplierMatches"]}
    assert "LB-CAT6-20M" in cab_skus

    fd_skus = {m["sku"] for m in catalog[2]["supplierMatches"]}
    assert "SD-32GB-FD" in fd_skus
    assert "SD-64GB-FD" not in fd_skus

    ssd_skus = {m["sku"] for m in catalog[3]["supplierMatches"]}
    assert "KIN-1TB-25" in ssd_skus
    assert "KIN-500GB-25" not in ssd_skus


def test_cross_brand_alternatives_2m_hdmi_with_ethernet() -> None:
    config = load_dictionary()
    catalog = [
        {
            "itemNo": "HD101-10129",
            "description": "HDMI 2M 4K CABLE UGREEN",
            "supplier": "SYNTECH",
            "cost": 55.0,
        }
    ]
    supplier_items = [
        {
            "supplierName": "Pinnacle",
            "sku": "2L-7D02H-1",
            "vendorCode": "2L-7D02H-1",
            "brand": "ATEN",
            "description": "Aten 2M High Speed True 4K HDMI Cable with Ethernet",
            "price": 60.0,
            "stockQty": 82,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Rectron",
            "sku": "2L-7D02H-1",
            "vendorCode": "2L-7D02H-1",
            "brand": "ATEN",
            "description": "2 m High Speed True 4K HDMI Cable with Ethernet",
            "price": 58.0,
            "stockQty": 1000,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, config)
    matched = [m for m in catalog[0]["supplierMatches"] if m["matchType"] == "alternative"]
    assert len(matched) == 2


def test_category_assisted_flash_drive_alternatives_and_usb2_isolation() -> None:
    config = load_dictionary()
    catalog = [
        {
            "itemNo": "HS-USB-M200-32G U2",
            "description": "32GB USB2 HIKISEMI",
            "cat": "FD",
            "supplier": "SYNTECH",
            "cost": 80.0,
        },
        {
            "itemNo": "AD-USB2-H4",
            "description": "4 PORT USB 2.0 HUB WITH SWITCH",
            "cat": "HUB",
            "supplier": "SYNTECH",
            "cost": 120.0,
        },
    ]
    supplier_items = [
        {
            "supplierName": "Syntech",
            "sku": "SD-32GB-FD",
            "vendorCode": "SD-32GB-FD",
            "brand": "SANDISK",
            "description": "SanDisk 32GB USB 2.0 Flash Drive Black",
            "price": 75.0,
            "stockQty": 40,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "SD-64GB-FD",
            "vendorCode": "SD-64GB-FD",
            "brand": "SANDISK",
            "description": "SanDisk 64GB USB 2.0 Flash Drive Black",
            "price": 110.0,
            "stockQty": 40,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "SD-32GB-MSD",
            "vendorCode": "SD-32GB-MSD",
            "brand": "SANDISK",
            "description": "SanDisk 32GB MicroSD Card",
            "price": 70.0,
            "stockQty": 30,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "UG-HUB-U2",
            "vendorCode": "UG-HUB-U2",
            "brand": "UGREEN",
            "description": "Ugreen 4 Port USB 2.0 Hub Black",
            "price": 110.0,
            "stockQty": 20,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "UG-CAB-U2-1M",
            "vendorCode": "UG-CAB-U2-1M",
            "brand": "UGREEN",
            "description": "Ugreen 1m USB 2.0 Cable Black",
            "price": 45.0,
            "stockQty": 50,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, config)

    fd_matches = {m["sku"]: m for m in catalog[0]["supplierMatches"]}
    assert "SD-32GB-FD" in fd_matches
    assert fd_matches["SD-32GB-FD"]["matchType"] == "alternative"
    assert "SD-64GB-FD" not in fd_matches
    assert "SD-32GB-MSD" not in fd_matches
    assert "UG-HUB-U2" not in fd_matches
    assert "UG-CAB-U2-1M" not in fd_matches

    hub_matches = {m["sku"] for m in catalog[1]["supplierMatches"]}
    assert "SD-32GB-FD" not in hub_matches


def test_xml_image_url_extraction_and_validation() -> None:
    syntech_xml = b"""<syntechstock>
      <stock>
        <product>
          <sku>IMG-SYN-1</sku>
          <name>Syntech Item With Featured</name>
          <featured_image>https://www.syntech.co.za/img1.jpg</featured_image>
          <all_images>https://www.syntech.co.za/fallback.jpg | https://www.syntech.co.za/img2.jpg</all_images>
        </product>
        <product>
          <sku>IMG-SYN-2</sku>
          <name>Syntech Item With AllImages Fallback</name>
          <featured_image>no_selection</featured_image>
          <all_images>https://www.syntech.co.za/from-all.jpg | https://www.syntech.co.za/img3.jpg</all_images>
        </product>
      </stock>
    </syntechstock>"""
    _, syn_items = parse_xml_feed(io.BytesIO(syntech_xml), "feedhandler.php.xml")
    assert syn_items[0]["imageUrl"] == "https://www.syntech.co.za/img1.jpg"
    assert syn_items[1]["imageUrl"] == "https://www.syntech.co.za/from-all.jpg"

    pinnacle_xml = b"""<Pinnacle>
      <PTH_XaltPL_Feed_SPMRH001>
        <StockCode>PIN-1</StockCode>
        <ProdName>Pinnacle Item</ProdName>
        <ProdImg>https://www.pinnacle.co.za/media/pin1.jpg</ProdImg>
      </PTH_XaltPL_Feed_SPMRH001>
      <PTH_XaltPL_Feed_SPMRH001>
        <StockCode>PIN-BAD</StockCode>
        <ProdName>Pinnacle Bad Img</ProdName>
        <ProdImg>ftp://invalid.example.com/placeholder.jpg</ProdImg>
      </PTH_XaltPL_Feed_SPMRH001>
    </Pinnacle>"""
    _, pin_items = parse_xml_feed(io.BytesIO(pinnacle_xml), "www.pinnacle.co.za.xml")
    assert pin_items[0]["imageUrl"] == "https://www.pinnacle.co.za/media/pin1.jpg"
    assert pin_items[1]["imageUrl"] is None

    asbis_xml = b"""<ProductCatalog>
      <Product>
        <ProductCode>ASB-1</ProductCode>
        <ProductDescription>Asbis Item</ProductDescription>
        <Image>https://www.it4profit.com/catalogimg/wic/1/ASB-1</Image>
        <Images>
          <Image>https://content.it4profit.com/pimg/s/resize/900x900x900x900/asb1.jpg</Image>
        </Images>
      </Product>
    </ProductCatalog>"""
    _, asb_items = parse_xml_feed(io.BytesIO(asbis_xml), "itemList.xml")
    assert asb_items[0]["imageUrl"] == "https://content.it4profit.com/pimg/s/resize/900x900x900x900/asb1.jpg"

    rct_xml = b"""<CollectionOfProductDto>
      <Value>
        <ProductDto>
          <Code>RCT-1</Code>
          <Title>Rectron Item</Title>
          <SellingPrice>100.0</SellingPrice>
          <OnHand>5</OnHand>
        </ProductDto>
      </Value>
    </CollectionOfProductDto>"""
    _, rct_items = parse_xml_feed(io.BytesIO(rct_xml), "Products.xml")
    assert rct_items[0]["imageUrl"] is None


def test_strict_exact_match_image_resolution_preserves_imageless_feeds() -> None:
    cfg = load_dictionary()
    catalog = [
        {
            "itemNo": "920-002562",
            "description": "LOGITECH MK120 USB KB MS COMBO",
            "supplier": "RECTRON",
            "cost": 169.95,
        },
        {
            "itemNo": "SE2725HM",
            "description": '27" FHD 100HZ DELL MONITOR',
            "supplier": "PINNACLE",
            "cost": 1889.97,
        },
        {
            "itemNo": "900097",
            "description": "65W TYPE-C POWER ADAPTER PORT",
            "supplier": "SYNTECH",
            "cost": 350.0,
        },
    ]
    supplier_items = [
        {
            "supplierName": "Rectron",
            "sku": "LOGI MK120 920-002562",
            "vendorCode": "920-002562",
            "brand": "Logitech",
            "description": "Logitech MK120 Combo",
            "price": 165.0,
            "stockQty": 50,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
            "imageUrl": None,
        },
        {
            "supplierName": "Pinnacle",
            "sku": "920-002562",
            "vendorCode": "920-002562",
            "brand": "Logitech",
            "description": "Logitech MK120 Desktop",
            "price": 175.0,
            "stockQty": 12,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
            "imageUrl": "https://www.pinnacle.co.za/mk120.jpg",
        },
        {
            "supplierName": "Pinnacle",
            "sku": "210-BQZW",
            "vendorCode": "210-BQZW",
            "brand": "Dell",
            "description": 'Dell SE2725HM 27" FHD Monitor',
            "price": 1850.0,
            "stockQty": 8,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
            "imageUrl": "https://www.pinnacle.co.za/se2725hm.jpg",
        },
        {
            "supplierName": "Syntech",
            "sku": "WX-WC105",
            "vendorCode": "WX-WC105",
            "brand": "WINX",
            "description": "WINX POWER Pro Type-C 65W GaN Wall Charger",
            "price": 273.0,
            "stockQty": 240,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
            "imageUrl": "https://www.syntech.co.za/wx-wc105.jpg",
        },
    ]
    match_catalog_to_supplier_items(catalog, supplier_items, cfg)

    # Rectron (image-less) stays in matches, while Pinnacle exact SKU supplies card imageUrl
    mk_suppliers = {m["supplierName"] for m in catalog[0]["supplierMatches"]}
    assert mk_suppliers == {"Rectron", "Pinnacle"}
    assert catalog[0]["imageUrl"] == "https://www.pinnacle.co.za/mk120.jpg"

    # Exact same brand & model/spec match (SE2725HM) resolves imageUrl
    assert catalog[1]["imageUrl"] == "https://www.pinnacle.co.za/se2725hm.jpg"

    # Cross-brand alternative keeps its own imageUrl, never sets main catalog item imageUrl
    assert catalog[2]["imageUrl"] is None
    assert catalog[2]["supplierMatches"][0]["imageUrl"] == "https://www.syntech.co.za/wx-wc105.jpg"


def test_search_unmatched_supplier_items_excludes_catalog_and_keeps_alternatives() -> None:
    cfg = load_dictionary()
    cfg = {**cfg, "alwaysGroup": [*cfg.get("alwaysGroup", []), ["CAT-ALWAYS", "XML-ALWAYS"]]}
    catalog = [
        {
            "itemNo": "UG-HDMI-10115",
            "description": "HDMI M TO M 1 METER UGREEN",
            "supplier": "SYNTECH",
            "cat": "CAB",
            "cost": 120.0,
        },
        {
            "itemNo": "ZAMHFF4ZEA",
            "description": "13-INCH MACBOOK NEO A18 PRO 8GB 256GB",
            "supplier": "ASBIS AFRICA (PTY) LTD",
            "cat": "NB",
            "cost": 15000.0,
        },
        {
            "itemNo": "HSC404U26Z1-4GB",
            "description": "DK DDR4 4GB 2666MHZ HIKSEMI",
            "supplier": "SYNTECH",
            "cat": "MEM",
            "cost": 250.0,
        },
        {
            "itemNo": "CAT-ALWAYS",
            "description": "SPECIAL ADAPTER",
            "supplier": "PINNACLE MICRO",
            "cat": "ADA",
            "cost": 100.0,
        },
        {
            "itemNo": "900097",
            "description": "65W TYPE-C POWER ADAPTER PORT",
            "supplier": "SYNTECH",
            "cat": "ADA",
            "cost": 350.0,
        },
    ]
    supplier_items = [
        # Matched via UGREEN 5-digit suffix
        {
            "supplierName": "Syntech",
            "sku": "HD101-10115",
            "vendorCode": "HD101-10115",
            "brand": "UGREEN",
            "description": "UGREEN HD101-10115 HDMI 4K Cable Male to Male 1m - Black",
            "price": 99.0,
            "stockQty": 8,
            "stockBreakdown": "CPT: 2, JHB: 5, DBN: 1",
            "eta": None,
            "url": "https://www.syntech.co.za/hd101",
            "imageUrl": "https://www.syntech.co.za/hd101.jpg",
            "category": "Cables",
        },
        # Matched via Apple ZA prefix
        {
            "supplierName": "Asbis",
            "sku": "MHFF4ZE/A",
            "vendorCode": "MHFF4ZE/A",
            "brand": "APPLE",
            "description": "13-inch MacBook Neo A18 Pro 8GB 256GB",
            "price": None,
            "stockQty": None,
            "stockBreakdown": None,
            "eta": None,
            "url": "https://content.it4profit.com/macbook",
            "imageUrl": "https://content.it4profit.com/macbook.jpg",
            "category": "Notebooks",
        },
        # Matched via fuzzy description
        {
            "supplierName": "Syntech",
            "sku": "HSC404U26Z1-4G",
            "vendorCode": "HSC404U26Z1-4G",
            "brand": "Hiksemi",
            "description": "Hiksemi Hiker 4GB DDR4 2666MHz Desktop Memory",
            "price": 210.0,
            "stockQty": 5,
            "stockBreakdown": "CPT: 1, JHB: 4, DBN: 0",
            "eta": "2026-12-20",
            "url": None,
            "imageUrl": None,
            "category": "Memory",
        },
        # Matched via alwaysGroup
        {
            "supplierName": "Pinnacle",
            "sku": "XML-ALWAYS",
            "vendorCode": "XML-ALWAYS",
            "brand": "Port",
            "description": "Port Special Adapter",
            "price": 95.0,
            "stockQty": 3,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
            "imageUrl": None,
            "category": "Adapters",
        },
        # Cross-brand alternative (NOT in STOCKLEVELINFO) -> MUST stay searchable as New item
        {
            "supplierName": "Syntech",
            "sku": "WX-WC105",
            "vendorCode": "WX-WC105",
            "brand": "WINX",
            "description": "WINX POWER Pro Type-C 65W GaN Wall Charger",
            "price": 273.0,
            "stockQty": 240,
            "stockBreakdown": "CPT: 100, JHB: 120, DBN: 20",
            "eta": "2026-12-18",
            "url": "https://www.syntech.co.za/wx-wc105",
            "imageUrl": "https://www.syntech.co.za/wx-wc105.jpg",
            "category": "Chargers",
        },
        # Brand new unmatched item at Pinnacle
        {
            "supplierName": "Pinnacle",
            "sku": "160519",
            "vendorCode": "PORT-160519",
            "brand": "Port",
            "description": 'Port Courchevel Black 14" Toploader Bag',
            "price": 501.16,
            "stockQty": 0,
            "stockBreakdown": None,
            "eta": None,
            "url": "https://www.pinnacle.co.za/160519",
            "imageUrl": "https://www.pinnacle.co.za/160519.jpg",
            "category": "Bags",
        },
    ]

    ctx = CatalogMatchContext(catalog, cfg)

    # Query < 2 chars returns empty
    assert search_unmatched_supplier_items("w", supplier_items, ctx)["items"] == []

    # Matched catalog items are excluded
    assert search_unmatched_supplier_items("HD101-10115", supplier_items, ctx)["items"] == []
    assert search_unmatched_supplier_items("MHFF4ZE/A", supplier_items, ctx)["items"] == []
    assert search_unmatched_supplier_items("Hiksemi 4GB DDR4", supplier_items, ctx)["items"] == []
    assert search_unmatched_supplier_items("XML-ALWAYS", supplier_items, ctx)["items"] == []

    # Cross-brand alternative is still searchable via synonym/typo ("usb-c" -> "Type-C")
    res_usbc = search_unmatched_supplier_items("usb-c 65w", supplier_items, ctx)
    assert len(res_usbc["items"]) == 1
    assert res_usbc["items"][0]["sku"] == "WX-WC105"
    assert res_usbc["items"][0]["stockBreakdown"] == "CPT: 100, JHB: 120, DBN: 20"
    assert res_usbc["items"][0]["eta"] == "2026-12-18"

    # Search by vendorCode and supplier filter
    res_bag = search_unmatched_supplier_items("PORT-160519", supplier_items, ctx, allowed_supplier_keys={"pinnacle"})
    assert len(res_bag["items"]) == 1
    assert res_bag["items"][0]["sku"] == "160519"
    assert (
        search_unmatched_supplier_items("PORT-160519", supplier_items, ctx, allowed_supplier_keys={"syntech"})["items"]
        == []
    )


def test_xml_search_endpoint_returns_unmatched_items(monkeypatch, tmp_path: Path) -> None:
    from app import main as main_module
    from app.session_store import session_store
    from app.xml_feeds import LoadedXmlFeed, xml_registry
    from tests.auth_helpers import make_authenticated_client

    stock_csv = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","MARGIN","IN STOCK","COST","SUPPLIER"\n'
        '"EXIST-1","EXISTING WIDGET","CAT1",1,1,20.0,10,50.0,"SYNTECH"\n'
    ).encode("cp1252")
    stock_file = tmp_path / "STOCKLEVELINFO.TXT"
    stock_file.write_bytes(stock_csv)

    monkeypatch.setattr(session_store, "active_stock_bytes", None)
    monkeypatch.setattr(session_store, "active_stock_filename", None)
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", stock_file)
    monkeypatch.setattr(main_module, "_catalog_ctx_cache", None)
    monkeypatch.setattr(xml_registry, "sync_local_directory", lambda _d: xml_registry.summaries())
    monkeypatch.setitem(
        xml_registry._feeds,
        "test:search",
        LoadedXmlFeed(
            feed_id="test:search",
            name="test.xml",
            supplier_name="Syntech",
            source="upload",
            items=[
                {
                    "supplierName": "Syntech",
                    "sku": "EXIST-1",
                    "vendorCode": "EXIST-1",
                    "brand": None,
                    "description": "Existing Widget",
                    "price": 45.0,
                    "stockQty": 5,
                    "stockBreakdown": None,
                    "eta": None,
                    "url": None,
                    "imageUrl": None,
                    "category": "Cat",
                },
                {
                    "supplierName": "Syntech",
                    "sku": "NEW-999",
                    "vendorCode": "NEW-999",
                    "brand": "Ubiquiti",
                    "description": "Ubiquiti Access Ultra Reader",
                    "price": 1999.0,
                    "stockQty": 3,
                    "stockBreakdown": "CPT: 1, JHB: 2, DBN: 0",
                    "eta": "2026-12-30",
                    "url": "https://www.syntech.co.za/new-999",
                    "imageUrl": "https://www.syntech.co.za/new-999.jpg",
                    "category": "Networking",
                },
            ],
        ),
    )
    try:
        client = make_authenticated_client()
        # Existing item even with needsOrder=False is excluded
        r_exist = client.get("/api/xml/search", params={"q": "EXIST-1"})
        assert r_exist.status_code == 200
        assert r_exist.json()["items"] == []

        # Unmatched item is returned with normalized supplier filter
        r_new = client.get(
            "/api/xml/search",
            params=[("q", "Ubiquiti"), ("suppliers", "SYNTECH DISTRIBUTION (PTY) LTD")],
        )
        assert r_new.status_code == 200
        body = r_new.json()
        assert body["totalMatches"] == 1
        assert body["truncated"] is False
        assert body["items"][0]["sku"] == "NEW-999"
        assert body["items"][0]["supplierKey"] == "syntech"
        assert body["items"][0]["imageUrl"] == "https://www.syntech.co.za/new-999.jpg"
    finally:
        xml_registry.remove_feed("test:search")
        monkeypatch.setattr(main_module, "_catalog_ctx_cache", None)


def test_xml_search_sort_by_cost_asc_and_desc(monkeypatch, tmp_path: Path) -> None:
    from app import main as main_module
    from app.session_store import session_store
    from app.xml_feeds import LoadedXmlFeed, xml_registry
    from tests.auth_helpers import make_authenticated_client

    stock_csv = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","MARGIN","IN STOCK","COST","SUPPLIER"\n'
        '"EXIST-1","EXISTING WIDGET","CAT1",1,1,20.0,10,50.0,"SYNTECH"\n'
    ).encode("cp1252")
    stock_file = tmp_path / "STOCKLEVELINFO.TXT"
    stock_file.write_bytes(stock_csv)

    monkeypatch.setattr(session_store, "active_stock_bytes", None)
    monkeypatch.setattr(session_store, "active_stock_filename", None)
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", stock_file)
    monkeypatch.setattr(main_module, "_catalog_ctx_cache", None)
    monkeypatch.setattr(xml_registry, "sync_local_directory", lambda _d: xml_registry.summaries())
    monkeypatch.setitem(
        xml_registry._feeds,
        "test:sort",
        LoadedXmlFeed(
            feed_id="test:sort",
            name="sort.xml",
            supplier_name="Syntech",
            source="upload",
            items=[
                {
                    "supplierName": "Syntech",
                    "sku": "NEW-MID",
                    "vendorCode": "NEW-MID",
                    "brand": "Acme",
                    "description": "Acme Widget Mid",
                    "price": 500.0,
                    "stockQty": 5,
                    "stockBreakdown": None,
                    "eta": None,
                    "url": None,
                    "imageUrl": None,
                    "category": "Cat",
                },
                {
                    "supplierName": "Syntech",
                    "sku": "NEW-HIGH",
                    "vendorCode": "NEW-HIGH",
                    "brand": "Acme",
                    "description": "Acme Widget High",
                    "price": 1500.0,
                    "stockQty": 5,
                    "stockBreakdown": None,
                    "eta": None,
                    "url": None,
                    "imageUrl": None,
                    "category": "Cat",
                },
                {
                    "supplierName": "Syntech",
                    "sku": "NEW-LOW",
                    "vendorCode": "NEW-LOW",
                    "brand": "Acme",
                    "description": "Acme Widget Low",
                    "price": 100.0,
                    "stockQty": 5,
                    "stockBreakdown": None,
                    "eta": None,
                    "url": None,
                    "imageUrl": None,
                    "category": "Cat",
                },
                {
                    "supplierName": "Asbis",
                    "sku": "NEW-NONE",
                    "vendorCode": "NEW-NONE",
                    "brand": "Acme",
                    "description": "Acme Widget Unpriced",
                    "price": None,
                    "stockQty": None,
                    "stockBreakdown": None,
                    "eta": None,
                    "url": None,
                    "imageUrl": None,
                    "category": "Cat",
                },
            ],
        ),
    )
    try:
        client = make_authenticated_client()

        r_asc = client.get(
            "/api/xml/search",
            params={"q": "Acme Widget", "sort_key": "cost", "sort_dir": "asc"},
        )
        assert r_asc.status_code == 200
        assert [it["sku"] for it in r_asc.json()["items"]] == [
            "NEW-LOW",
            "NEW-MID",
            "NEW-HIGH",
            "NEW-NONE",
        ]

        r_desc = client.get(
            "/api/xml/search",
            params={"q": "Acme Widget", "sort_key": "cost", "sort_dir": "desc"},
        )
        assert r_desc.status_code == 200
        assert [it["sku"] for it in r_desc.json()["items"]] == [
            "NEW-HIGH",
            "NEW-MID",
            "NEW-LOW",
            "NEW-NONE",
        ]
    finally:
        xml_registry.remove_feed("test:sort")
        monkeypatch.setattr(main_module, "_catalog_ctx_cache", None)


def test_ryzen_r7_matches_ryzen_7_in_xml_and_isolates_tiers() -> None:
    cfg = load_dictionary()
    catalog = [
        {
            "itemNo": "82YU-R7-7730U",
            "description": 'LENOVO V15 R7-7730U 16GB 512GB 15.6" W11H',
            "supplier": "PINNACLE",
            "cat": "LAP",
            "cost": 9500.0,
        }
    ]
    supplier_items = [
        {
            "supplierName": "Pinnacle",
            "sku": "LEN-V15-R7",
            "vendorCode": "LEN-V15-R7",
            "brand": "LENOVO",
            "description": 'Lenovo V15 Ryzen 7 7730U 16GB 512GB 15.6" W11H',
            "price": 9200.0,
            "stockQty": 5,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Pinnacle",
            "sku": "LEN-V15-R5",
            "vendorCode": "LEN-V15-R5",
            "brand": "LENOVO",
            "description": 'Lenovo V15 Ryzen 5 7520U 16GB 512GB 15.6" W11H',
            "price": 7900.0,
            "stockQty": 8,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Rectron",
            "sku": "HP-255-R5",
            "vendorCode": "HP-255-R5",
            "brand": "HP",
            "description": 'HP 255 R5 16GB 512GB 15.6" W11H',
            "price": 8100.0,
            "stockQty": 4,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, cfg)
    matched_skus = {m["sku"] for m in catalog[0]["supplierMatches"]}
    assert "LEN-V15-R7" in matched_skus
    assert "LEN-V15-R5" not in matched_skus
    assert "HP-255-R5" not in matched_skus


def test_search_unmatched_supplier_items_in_stock_only() -> None:
    cfg = load_dictionary()
    ctx = CatalogMatchContext([], cfg)
    supplier_items = [
        {
            "supplierName": "Syntech",
            "sku": "STK-ZERO",
            "vendorCode": "STK-ZERO",
            "brand": "Ubiquiti",
            "description": "Ubiquiti Switch Zero Stock",
            "price": 1000.0,
            "stockQty": 0,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Asbis",
            "sku": "STK-NONE",
            "vendorCode": "STK-NONE",
            "brand": "Ubiquiti",
            "description": "Ubiquiti Switch Unknown Stock",
            "price": 1100.0,
            "stockQty": None,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
        {
            "supplierName": "Syntech",
            "sku": "STK-POS",
            "vendorCode": "STK-POS",
            "brand": "Ubiquiti",
            "description": "Ubiquiti Switch In Stock",
            "price": 1200.0,
            "stockQty": 4,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
        },
    ]

    all_res = search_unmatched_supplier_items("Ubiquiti Switch", supplier_items, ctx, in_stock_only=False)
    assert [it["sku"] for it in all_res["items"]] == ["STK-POS", "STK-NONE", "STK-ZERO"]
    assert all_res["totalMatches"] == 3

    in_stock_res = search_unmatched_supplier_items("Ubiquiti Switch", supplier_items, ctx, in_stock_only=True, limit=1)
    assert [it["sku"] for it in in_stock_res["items"]] == ["STK-POS"]
    assert in_stock_res["totalMatches"] == 1
    assert in_stock_res["truncated"] is False


def test_xml_search_endpoint_in_stock_only(monkeypatch, tmp_path: Path) -> None:
    from app import main as main_module
    from app.session_store import session_store
    from app.xml_feeds import LoadedXmlFeed, xml_registry
    from tests.auth_helpers import make_authenticated_client

    stock_csv = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","MARGIN","IN STOCK","COST","SUPPLIER"\n'
        '"EXIST-1","EXISTING WIDGET","CAT1",1,1,20.0,10,50.0,"SYNTECH"\n'
    ).encode("cp1252")
    stock_file = tmp_path / "STOCKLEVELINFO.TXT"
    stock_file.write_bytes(stock_csv)

    monkeypatch.setattr(session_store, "active_stock_bytes", None)
    monkeypatch.setattr(session_store, "active_stock_filename", None)
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", stock_file)
    monkeypatch.setattr(main_module, "_catalog_ctx_cache", None)
    monkeypatch.setattr(xml_registry, "sync_local_directory", lambda _d: xml_registry.summaries())
    monkeypatch.setitem(
        xml_registry._feeds,
        "test:instock",
        LoadedXmlFeed(
            feed_id="test:instock",
            name="instock.xml",
            supplier_name="Syntech",
            source="upload",
            items=[
                {
                    "supplierName": "Syntech",
                    "sku": "NEW-OOS",
                    "vendorCode": "NEW-OOS",
                    "brand": "Acme",
                    "description": "Acme Router Out of Stock",
                    "price": 500.0,
                    "stockQty": 0,
                    "stockBreakdown": None,
                    "eta": None,
                    "url": None,
                    "imageUrl": None,
                    "category": "Cat",
                },
                {
                    "supplierName": "Asbis",
                    "sku": "NEW-ASBIS",
                    "vendorCode": "NEW-ASBIS",
                    "brand": "Acme",
                    "description": "Acme Router Unknown Stock",
                    "price": 600.0,
                    "stockQty": None,
                    "stockBreakdown": None,
                    "eta": None,
                    "url": None,
                    "imageUrl": None,
                    "category": "Cat",
                },
                {
                    "supplierName": "Syntech",
                    "sku": "NEW-INSTOCK",
                    "vendorCode": "NEW-INSTOCK",
                    "brand": "Acme",
                    "description": "Acme Router In Stock",
                    "price": 700.0,
                    "stockQty": 7,
                    "stockBreakdown": None,
                    "eta": None,
                    "url": None,
                    "imageUrl": None,
                    "category": "Cat",
                },
            ],
        ),
    )
    try:
        client = make_authenticated_client()

        r_all = client.get("/api/xml/search", params={"q": "Acme Router", "in_stock_only": "false"})
        assert r_all.status_code == 200
        assert r_all.json()["totalMatches"] == 3
        assert {it["sku"] for it in r_all.json()["items"]} == {
            "NEW-OOS",
            "NEW-ASBIS",
            "NEW-INSTOCK",
        }

        r_instock = client.get(
            "/api/xml/search",
            params={"q": "Acme Router", "in_stock_only": "true", "limit": 1},
        )
        assert r_instock.status_code == 200
        body = r_instock.json()
        assert body["totalMatches"] == 1
        assert body["truncated"] is False
        assert [it["sku"] for it in body["items"]] == ["NEW-INSTOCK"]
    finally:
        xml_registry.remove_feed("test:instock")
        monkeypatch.setattr(main_module, "_catalog_ctx_cache", None)


def test_real_dataset_regressions_fuzzy_and_alternatives() -> None:
    cfg = load_dictionary()
    catalog = [
        {
            "itemNo": "RAM-DK-1",
            "description": "DK DDR4 8GB 2666MHZ MEMCO",
            "cat": "MEM",
            "supplier": "DistA",
            "cost": 300.0,
        },
        {
            "itemNo": "MB-H110",
            "description": "H110 INTEL 1151 MOTHERBOARD",
            "cat": "MB",
            "supplier": "DistA",
            "cost": 900.0,
        },
        {"itemNo": "RJ45", "description": "RJ45 CONNECTORS EACH", "cat": "CNC", "supplier": "DistA", "cost": 2.0},
        {
            "itemNo": "L9911",
            "description": "3 IN 1 ECO TANK PRINTER PRINTCO",
            "cat": "PRE",
            "supplier": "DistA",
            "cost": 2500.0,
        },
        {
            "itemNo": "MB-AM5",
            "description": "BRAND-A B840M ATX AM5 MOTHERBOARD",
            "cat": "MB",
            "supplier": "DistA",
            "cost": 2100.0,
        },
        {
            "itemNo": "RAM-D5-48",
            "description": "NB DDR5 16GB 4800MHZ MEMCO",
            "cat": "MEM",
            "supplier": "DistA",
            "cost": 800.0,
        },
        {
            "itemNo": "RAM-D3-13",
            "description": "NB 8GB DDR3 1333MHZ MEMCO",
            "cat": "MEM",
            "supplier": "DistA",
            "cost": 250.0,
        },
        {
            "itemNo": "SSD-2280",
            "description": "M.2 NVME GEN4 2TB STORECO SSD",
            "cat": "SSD",
            "supplier": "DistA",
            "cost": 1800.0,
        },
        {
            "itemNo": "MON-27-FHD",
            "description": '27" FHD IPS BRAND-A MONITOR',
            "cat": "MON",
            "supplier": "DistA",
            "cost": 2200.0,
        },
        {
            "itemNo": "AD-UC-HDMI",
            "description": "USBC TO HDMI F ADAPTER CABLECO",
            "cat": "ADA",
            "supplier": "DistA",
            "cost": 200.0,
        },
        {
            "itemNo": "KBC-WL",
            "description": "BRAND-A WIRELESS KEYBOARD COMBO",
            "cat": "KBC",
            "supplier": "DistA",
            "cost": 400.0,
        },
        {
            "itemNo": "PSU-650",
            "description": "650W POWER SUPPLY POWERCO",
            "cat": "PSU",
            "supplier": "DistA",
            "cost": 900.0,
        },
    ]
    supplier_items = [
        {
            "supplierName": "DistA",
            "sku": "RAM-NB-1",
            "vendorCode": "RAM-NB-1",
            "brand": "MEMCO",
            "description": "MemCo 8GB DDR4 2666MHz Notebook Memory",
            "price": 290.0,
            "stockQty": 10,
        },
        {
            "supplierName": "DistA",
            "sku": "IOT-H110",
            "vendorCode": "IOT-H110",
            "brand": "NETCO",
            "description": "NetCo Smart H110 IR & IoT Hub",
            "price": 450.0,
            "stockQty": 5,
        },
        {
            "supplierName": "DistA",
            "sku": "CAB-C6-RJ45",
            "vendorCode": "CAB-C6-RJ45",
            "brand": "CABLECO",
            "description": "CableCo RJ45 CAT6 1m LAN Network Cable",
            "price": 30.0,
            "stockQty": 50,
        },
        {
            "supplierName": "DistA",
            "sku": "INK-103-BK",
            "vendorCode": "INK-103-BK",
            "brand": "PRINTCO",
            "description": "PrintCo 103 Black Ink Bottle EcoTank L9911",
            "price": 150.0,
            "stockQty": 20,
        },
        {
            "supplierName": "DistA",
            "sku": "MB-LGA1700",
            "vendorCode": "MB-LGA1700",
            "brand": "BRAND-A",
            "description": "Brand-A B760M LGA1700 ATX Motherboard",
            "price": 2000.0,
            "stockQty": 4,
        },
        {
            "supplierName": "DistA",
            "sku": "RAM-D5-56",
            "vendorCode": "RAM-D5-56",
            "brand": "OTHER",
            "description": "Other 16GB DDR5 5600MHz Notebook Memory",
            "price": 790.0,
            "stockQty": 12,
        },
        {
            "supplierName": "DistA",
            "sku": "RAM-D3-16",
            "vendorCode": "RAM-D3-16",
            "brand": "OTHER",
            "description": "Other 8GB DDR3 1600MHz Notebook Memory",
            "price": 240.0,
            "stockQty": 12,
        },
        {
            "supplierName": "DistA",
            "sku": "SSD-2230",
            "vendorCode": "SSD-2230",
            "brand": "OTHER",
            "description": "Other 2TB M.2 NVMe 2230 SSD",
            "price": 1900.0,
            "stockQty": 6,
        },
        {
            "supplierName": "DistA",
            "sku": "MON-27-OLED",
            "vendorCode": "MON-27-OLED",
            "brand": "OTHER",
            "description": 'Other 27" QD-OLED 480Hz Gaming Monitor',
            "price": 12000.0,
            "stockQty": 2,
        },
        {
            "supplierName": "DistA",
            "sku": "HUB-4IN1",
            "vendorCode": "HUB-4IN1",
            "brand": "OTHER",
            "description": "Other 4-in-1 Type-C to Dual HDMI Hub",
            "price": 450.0,
            "stockQty": 15,
        },
        {
            "supplierName": "DistA",
            "sku": "KB-SOLO",
            "vendorCode": "KB-SOLO",
            "brand": "OTHER",
            "description": "Other Wireless Keyboard Black",
            "price": 300.0,
            "stockQty": 20,
        },
        {
            "supplierName": "DistA",
            "sku": "CHG-65W",
            "vendorCode": "CHG-65W",
            "brand": "POWERCO",
            "description": "PowerCo 65W USB-C Laptop Charger",
            "price": 350.0,
            "stockQty": 18,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, cfg)
    for item in catalog:
        assert item["supplierMatches"] == [], f"Unexpected false match for {item['itemNo']}: {item['supplierMatches']}"


def test_alternative_match_superset_upgrades_and_guardrails() -> None:
    cfg = load_dictionary()
    catalog = [
        {
            "itemNo": "HV-NOAUD",
            "description": "HDMI TO VGA NO AUDIO ADAPTER BRAND-A",
            "cat": "ADA",
            "supplier": "DistA",
            "cost": 120.0,
        },
        {
            "itemNo": "HV-AUD",
            "description": "HDMI TO VGA WITH AUDIO ADAPTER BRAND-A",
            "cat": "ADA",
            "supplier": "DistA",
            "cost": 140.0,
        },
        {
            "itemNo": "MON-27-100",
            "description": '27" FHD 100HZ IPS MONITOR BRAND-A',
            "cat": "MON",
            "supplier": "DistA",
            "cost": 2100.0,
        },
        {
            "itemNo": "MON-27-144",
            "description": '27" FHD 144HZ IPS MONITOR BRAND-A',
            "cat": "MON",
            "supplier": "DistA",
            "cost": 2500.0,
        },
    ]
    supplier_items = [
        {
            "supplierName": "DistB",
            "sku": "SUP-HV-AUD",
            "vendorCode": "SUP-HV-AUD",
            "brand": "BRAND-B",
            "description": "Brand-B 1080P HDMI to VGA Adapter with Audio",
            "price": 110.0,
            "stockQty": 12,
        },
        {
            "supplierName": "DistB",
            "sku": "SUP-HV-NOAUD",
            "vendorCode": "SUP-HV-NOAUD",
            "brand": "BRAND-B",
            "description": "Brand-B 1080P HDMI to VGA Adapter No Audio",
            "price": 95.0,
            "stockQty": 10,
        },
        {
            "supplierName": "DistB",
            "sku": "SUP-MON-27-144",
            "vendorCode": "SUP-MON-27-144",
            "brand": "BRAND-B",
            "description": 'Brand-B 27" FHD 144Hz IPS Monitor',
            "price": 2300.0,
            "stockQty": 6,
        },
        {
            "supplierName": "DistB",
            "sku": "SUP-MON-27-100",
            "vendorCode": "SUP-MON-27-100",
            "brand": "BRAND-B",
            "description": 'Brand-B 27" FHD 100Hz IPS Monitor',
            "price": 1950.0,
            "stockQty": 8,
        },
        {
            "supplierName": "DistB",
            "sku": "SUP-MON-27-QHD144",
            "vendorCode": "SUP-MON-27-QHD144",
            "brand": "BRAND-B",
            "description": 'Brand-B 27" QHD 144Hz IPS Monitor',
            "price": 3200.0,
            "stockQty": 4,
        },
        {
            "supplierName": "DistB",
            "sku": "SUP-MON-24-144",
            "vendorCode": "SUP-MON-24-144",
            "brand": "BRAND-B",
            "description": 'Brand-B 24" FHD 144Hz IPS Monitor',
            "price": 1800.0,
            "stockQty": 7,
        },
        {
            "supplierName": "DistB",
            "sku": "SUP-MON-27-OLED144",
            "vendorCode": "SUP-MON-27-OLED144",
            "brand": "BRAND-B",
            "description": 'Brand-B 27" FHD 144Hz OLED Monitor',
            "price": 8500.0,
            "stockQty": 2,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, cfg)
    by_id = {it["itemNo"]: {m["sku"]: m for m in it["supplierMatches"]} for it in catalog}

    # HDMI->VGA: with-audio is a valid score-90 upgrade for no-audio; reverse (downgrade) is blocked
    assert by_id["HV-NOAUD"]["SUP-HV-AUD"]["matchType"] == "alternative"
    assert by_id["HV-NOAUD"]["SUP-HV-AUD"]["matchScore"] == 90
    assert "SUP-HV-NOAUD" not in by_id["HV-AUD"]

    # Monitors: 144Hz FHD matches 100Hz FHD at score 90; mismatched res/size/panel & 100Hz downgrade stay blocked
    assert by_id["MON-27-100"]["SUP-MON-27-144"]["matchType"] == "alternative"
    assert by_id["MON-27-100"]["SUP-MON-27-144"]["matchScore"] == 90
    assert "SUP-MON-27-QHD144" not in by_id["MON-27-100"]
    assert "SUP-MON-24-144" not in by_id["MON-27-100"]
    assert "SUP-MON-27-OLED144" not in by_id["MON-27-100"]
    assert "SUP-MON-27-100" not in by_id["MON-27-144"]


def test_syntech_attributes_alternate_pinnacle_tag_and_summary_scan() -> None:
    from app.xml_feeds import LoadedXmlFeed

    syntech_xml = b"""<syntechstock>
      <stock>
        <product>
          <sku>SYN-ATTR-1</sku>
          <name>Test Monitor</name>
          <price>2499.00</price>
          <cptstock>3</cptstock>
          <jhbstock>2</jhbstock>
          <dbnstock>1</dbnstock>
          <attributes>
            <brand>DELL</brand>
            <ean>5397184123456</ean>
            <warranty>36 Months</warranty>
          </attributes>
        </product>
      </stock>
    </syntechstock>"""
    sup_name, syn_items = parse_xml_feed(io.BytesIO(syntech_xml), "feedhandler.php.xml")
    assert sup_name == "Syntech"
    assert len(syn_items) == 1
    assert syn_items[0]["brand"] == "DELL"
    assert syn_items[0]["barcode"] == "5397184123456"
    assert syn_items[0]["warranty"] == 36
    assert syn_items[0]["stockQty"] == 6

    pinnacle_alt_xml = b"""<Pinnacle>
      <Product>
        <StockCode>PIN-ALT-1</StockCode>
        <ProdName>Pinnacle Alt Tag Item</ProdName>
        <Brand>HP</Brand>
        <ProdPriceExclVAT>150.50</ProdPriceExclVAT>
        <ProdQty>9</ProdQty>
      </Product>
    </Pinnacle>"""
    pin_sup, pin_items = parse_xml_feed(io.BytesIO(pinnacle_alt_xml), "www.pinnacle.co.za.xml")
    assert pin_sup == "Pinnacle"
    assert len(pin_items) == 1
    assert pin_items[0]["sku"] == "PIN-ALT-1"
    assert pin_items[0]["price"] == 150.5
    assert pin_items[0]["stockQty"] == 9

    items = [{"sku": f"EMPTY-{i}", "price": None, "stockQty": None, "imageUrl": None} for i in range(55)]
    items.append(
        {
            "sku": "POP-55",
            "price": 120.0,
            "stockQty": 4,
            "imageUrl": "https://example.com/item.jpg",
        }
    )
    feed = LoadedXmlFeed(
        feed_id="test:summary",
        name="summary.xml",
        supplier_name="TestSup",
        source="upload",
        items=items,
    )
    summary = feed.to_summary()
    assert summary["hasStock"] is True
    assert summary["hasPrice"] is True
    assert summary["hasImages"] is True


def test_pass3_itemno_in_description_matches_with_disjoint_descriptions() -> None:
    cfg = load_dictionary()
    catalog = [
        {
            "itemNo": "ZXQ9842",
            "description": "ALPHA WIDGET UNIT",
            "cat": "",
            "supplier": "DistA",
            "cost": 100.0,
        },
        {
            "itemNo": "A12",
            "description": "OMEGA THINGAMABOB",
            "cat": "",
            "supplier": "DistA",
            "cost": 50.0,
        },
    ]
    supplier_items = [
        {
            "supplierName": "DistA",
            "sku": "SUP-COMPLETELY-OTHER",
            "vendorCode": "V-OTHER-99",
            "description": "BERYLLIUM GADGET REF ZXQ9842",
            "price": 95.0,
            "stockQty": 5,
        },
        {
            "supplierName": "DistA",
            "sku": "SUP-SHORT-CODE",
            "vendorCode": "V-SHORT-1",
            "description": "BERYLLIUM GADGET REF A12",
            "price": 45.0,
            "stockQty": 5,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, cfg)
    by_id = {it["itemNo"]: {m["sku"]: m for m in it["supplierMatches"]} for it in catalog}

    assert "SUP-COMPLETELY-OTHER" in by_id["ZXQ9842"]
    assert by_id["ZXQ9842"]["SUP-COMPLETELY-OTHER"]["matchType"] == "fuzzy"
    assert by_id["ZXQ9842"]["SUP-COMPLETELY-OTHER"]["matchScore"] == 95
    # Short code (< 4 chars) must not match via Pass 3
    assert "SUP-SHORT-CODE" not in by_id["A12"]


def test_pass3_itemno_in_description_respects_conflicting_types_and_generic_codes() -> None:
    cfg = load_dictionary()
    catalog = [
        {
            "itemNo": "MKP7741",
            "description": "ACME LAPTOP",
            "cat": "",
            "supplier": "DistA",
            "cost": 5000.0,
        },
        {
            "itemNo": "DDR4",
            "description": "GENERIC ITEM",
            "cat": "",
            "supplier": "DistA",
            "cost": 100.0,
        },
    ]
    supplier_items = [
        {
            "supplierName": "DistA",
            "sku": "SUP-BAG-7741",
            "vendorCode": "V-BAG-7741",
            "description": "CANVAS BACKPACK FITS MKP7741",
            "price": 250.0,
            "stockQty": 10,
        },
        {
            "supplierName": "DistA",
            "sku": "SUP-GEN-DDR4",
            "vendorCode": "V-GEN-DDR4",
            "description": "UNRELATED MODULE DDR4",
            "price": 120.0,
            "stockQty": 10,
        },
    ]

    match_catalog_to_supplier_items(catalog, supplier_items, cfg)
    by_id = {it["itemNo"]: {m["sku"]: m for m in it["supplierMatches"]} for it in catalog}

    assert "SUP-BAG-7741" not in by_id["MKP7741"]
    assert "SUP-GEN-DDR4" not in by_id["DDR4"]
