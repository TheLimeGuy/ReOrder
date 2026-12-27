from __future__ import annotations

from app.description_matcher import _FeatureTable, load_dictionary


def _extract(desc: str, *, cat: str = "", item_no: str = "", sku: str = "", category: str = ""):
    cfg = load_dictionary()
    item = {"description": desc, "cat": cat, "itemNo": item_no, "sku": sku, "category": category}
    ft = _FeatureTable([item], cfg)
    return ft.attr_keys[0]


def test_flash_drive_and_memory_cards() -> None:
    assert _extract("SanDisk Ultra 64GB USB 3.0 Flash Drive", cat="FD") == ("flashdrive", "64gb", False, False)
    assert _extract("SanDisk Dual Drive 128GB USB-A USB-C Flash Drive", cat="FD") == (
        "flashdrive",
        "128gb",
        True,
        False,
    )
    assert _extract("Kingston DataTraveler 64GB USB-C Flash Drive", cat="FD") == ("flashdrive", "64gb", False, True)
    # Flash drive rule returns None when microsd is present to prevent cross-category collision
    assert _extract("SanDisk 64GB MicroSD Flash Drive") is None
    assert _extract("SanDisk 64GB MicroSD Card") == ("microsd", "64gb")
    assert _extract("SanDisk 128GB SDXC SD Card") == ("sdcard", "128gb")
    assert _extract("SanDisk 256GB MicroSD Express Card") is None


def test_enclosures_ssds_and_hdds() -> None:
    assert _extract('Orico 3.5" SATA HDD Enclosure', cat="ENC") == ("enclosure", "3.5-sata")
    assert _extract("Ugreen M.2 NVMe SSD Enclosure") == ("enclosure", "m2")
    assert _extract('Orico 2.5" SATA SSD Enclosure') == ("enclosure", "2.5-sata")

    assert _extract("Samsung 870 EVO 500GB 2.5 SATA SSD", cat="SSD") == ("ssd", "internal", "2.5-sata", "512gb")
    assert _extract("Samsung 990 PRO 1TB M.2 2280 NVMe SSD", cat="SSD") == ("ssd", "internal", "m2-2280", "1tb")
    assert _extract("Corsair MP600 1TB M.2 2230 NVMe SSD", cat="SSD") == ("ssd", "internal", "m2-2230", "1tb")
    assert _extract("Crucial 2TB PCIe Gen5 M.2 NVMe SSD", cat="SSD") == ("ssd", "internal", "m2-gen5", "2tb")
    assert _extract("Kingston 480GB mSATA SSD", cat="SSD") == ("ssd", "internal", "msata", "512gb")
    assert _extract("Samsung T7 1TB Portable External SSD", cat="SSD") == ("ssd", "external", "1tb")
    assert _extract("Kingston DC600M 960GB Enterprise SATA SSD", cat="SSD") == (
        "ssd",
        "enterprise",
        "2.5-sata",
        "1tb",
    )
    assert _extract("Server Caddy 1TB SSD Carrier", cat="SSD") is None

    assert _extract("WD Elements 2TB External Portable HDD", cat="HDD") == ("hdd", "external-2.5", "2tb")
    assert _extract('Seagate Expansion 4TB Desktop 3.5" External HDD', cat="HDD") == ("hdd", "external-3.5", "4tb")
    assert _extract('Seagate Expansion 4TB Desktop 3.5" External HDD') == ("hdd", "external-3.5", "4tb")
    assert _extract("ASUS Desktop PC R5 2TB HDD") is None
    assert _extract("HP ProDesk Desktop i5 1TB HDD External WiFi") is None
    assert _extract("Seagate SkyHawk 4TB Surveillance HDD", cat="HDD") == ("hdd", "internal", "surveillance", "4tb")
    assert _extract("Seagate IronWolf 4TB NAS HDD", cat="HDD") == ("hdd", "internal", "nas", "4tb")
    assert _extract("Seagate Exos 4TB Enterprise HDD", cat="HDD") == ("hdd", "internal", "enterprise", "4tb")
    assert _extract("WD Blue 1TB HDD", cat="HDD") == ("hdd", "internal", "desktop", "1tb")


def test_ram_monitors_and_switches() -> None:
    assert _extract("Crucial 16GB DDR4 3200MHz SODIMM Notebook RAM") == (
        "ram",
        "ddr4",
        "sodimm",
        "16gb",
        "3200mhz",
        False,
    )
    assert _extract("Corsair 32GB (2x16GB) DDR5 6000MHz Desktop Kit DIMM") == (
        "ram",
        "ddr5",
        "udimm",
        "32gb",
        "6000mhz",
        True,
    )
    assert _extract("Samsung 32GB DDR4 2666MHz ECC RDIMM Server RAM") == (
        "ram",
        "ddr4",
        "ecc-rdimm",
        "32gb",
        "2666mhz",
        False,
    )
    assert _extract("RTX 4060 8GB GDDR6 Graphics Card") is None

    assert _extract("Dell 23.8 inch FHD 1920x1080 Monitor", cat="MON") == (
        "monitor",
        '24"',
        "fhd",
        False,
        False,
        "std-hz",
    )
    assert _extract("LG 31.5 inch 4K UHD OLED 144Hz Curved Monitor", cat="MON") == (
        "monitor",
        '32"',
        "4k",
        True,
        True,
        "high-hz",
    )
    assert _extract("Acer 21.5 inch FHD Monitor", cat="MON") == ("monitor", '22"', "fhd", False, False, "std-hz")
    assert _extract("HP 15.6 inch Laptop Monitor Replacement Screen", cat="MON") is None

    assert _extract("TP-Link TL-SG108 8-Port Gigabit Unmanaged Switch", cat="NCS", item_no="TL-SG108") == (
        "switch",
        "8",
        "gigabit",
        False,
        False,
    )
    assert _extract("D-Link 16-Port 10/100 PoE Smart Managed Switch", cat="NCS") == (
        "switch",
        "16",
        "10/100",
        True,
        True,
    )
    assert _extract("4-Port USB KVM Switch", cat="NCS") is None


def test_cables_routers_chargers_bags_and_power() -> None:
    assert _extract("HDMI 2m 4K Cable", cat="CAB") == ("cable", "hdmi", "2m", "4k")
    assert _extract("HDMI 2.1 8K 3m Cable", cat="CAB") == ("cable", "hdmi", "3m", "8k")
    assert _extract("Cat6 Patch Cable 5m", cat="CAB") == ("cable", "cat6", "5m")
    assert _extract("USB-C to USB-C 100W 2m Cable", cat="CAB") == ("cable", "usb-c-to-usb-c", "2m", "100w")

    assert _extract("TP-Link AX3000 Dual Band Wi-Fi Router", cat="NCR") == ("router", "ax3000")
    assert _extract("TP-Link AX3000 Mesh System", cat="NCR") is None

    assert _extract("Ugreen 65W GaN USB-C Charger", cat="ADA") == ("charger", "usb-c", "65w")
    assert _extract("HP 65W Laptop Power Adapter", cat="ADA") == ("charger", "hp", "65w")
    assert _extract("Universal 90W Power Adapter", cat="ADA") == ("charger", "universal", "90w")

    assert _extract("Port Designs 15.6 inch Laptop Backpack") == ("backpack", '15.6-16"')
    assert _extract("Targus 14 inch Sleeve") == ("sleeve", '14"')

    assert _extract("Romoss 20000mAh Power Bank", cat="PB") == ("powerbank", "20000mah")

    assert _extract("DisplayPort to HDMI Adapter") == ("adapter-dir", "dp-to-hdmi")
    assert _extract("MiniDP to HDMI Adapter") is None
    assert _extract("HDMI to VGA Adapter with Audio") == ("adapter-dir", "hdmi-to-vga", True)
    assert _extract("HDMI to VGA Adapter No Audio") == ("adapter-dir", "hdmi-to-vga", False)

    assert _extract("Cooler Master 240mm AIO Liquid CPU Cooler") == ("cooler", "aio", "240mm")
    assert _extract("Antec 750W 80+ Gold Fully Modular PSU", cat="PSU") == ("psu", "750w", "gold", "modular")
    assert _extract("Corsair 650W Bronze Non-Modular Power Supply", cat="PSU") == (
        "psu",
        "650w",
        "bronze",
        "non-modular",
    )

    assert _extract("Generic Desk Lamp Warm White") is None
