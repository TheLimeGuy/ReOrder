import { describe, expect, it } from "vitest";
import { fuzzyMatchScore, normalizeQuery, prepareSearchQuery } from "../lib/fuzzySearch";
import type { DictionaryConfig } from "../types/stock";

const baseDict: DictionaryConfig = {
  synonyms: {
    bk: "black",
    bt: "bluetooth",
    hs: "headset",
    kb: "keyboard",
    fd: "flashdrive",
    adaptor: "adapter",
    "usb3.0": "usb3",
    "usb2.0": "usb2",
    "2.4g": "2.4ghz",
    w11p: "win11pro",
    mice: "mouse",
  },
  typos: {
    logitec: "logitech",
    blutooth: "bluetooth",
    hikisemi: "hiksemi",
    reddragon: "redragon",
    lightninng: "lightning",
    catridge: "cartridge",
    extention: "extension",
  },
  phraseReplacements: {
    "type c": "usb-c",
    "usb c": "usb-c",
    "usb a": "usb-a",
    "usb to lightning": "usb-a to lightning",
    "to lighting": "to lightning",
    '23.8"': '24"',
    "2.4 ghz": "2.4ghz",
    "usb 3.0": "usb3",
    "office 365": "microsoft 365",
    "win 11 pro": "win11pro",
    "win 11 home": "win11home",
    "windows 11 pro": "win11pro",
    "windows 11 home": "win11home",
    "fast ethernet": "fast-ethernet",
    "dell op": "dell optiplex",
    "dell lat": "dell latitude",
    "keyboard and mouse": "keyboard mouse combo",
    "solid state drive": "ssd",
  },
  ignoredForGrouping: ["black", "blue", "red", "white", "cyan"],
  sizePattern: "",
  exclusiveTypes: [],
  brandTokens: ["logitech", "dell", "hiksemi", "redragon", "ugreen", "epson"],
  neverGroup: [],
  alwaysGroup: [],
};

describe("fuzzySearch normalization parity", () => {
  it("normalizes pre-phrase typos, ug- prefix, inch/unit variants, dots, leading zeros, and color suffixes", () => {
    expect(normalizeQuery("1M USB TO LIGHTNINNG", baseDict)).toBe("1m usb-a to lightning");
    expect(normalizeQuery("UG-10115", baseDict)).toBe("ugreen 10115");
    expect(normalizeQuery("24 inch FHD monitor", baseDict)).toBe('24" fhd monitor');
    expect(normalizeQuery('23.8" FHD monitor', baseDict)).toBe('24" fhd monitor');
    expect(normalizeQuery("2 m 65 w cable", baseDict)).toBe("2m 65w cable");
    expect(normalizeQuery(".500gb SSD 05m cable", baseDict)).toBe("500gb ssd 5m cable");
    expect(normalizeQuery("SJIC42P-BK ink", baseDict)).toBe("sjic42p ink");
  });

  it("guards ms/mouse, ink colors, usb 3.0, cpu tiers, 2.4 ghz, and lighting", () => {
    expect(normalizeQuery("MS Office 365", baseDict)).toBe("ms microsoft 365");
    expect(normalizeQuery("MS Windows 11 Pro", baseDict)).toBe("ms win11pro");
    expect(normalizeQuery("MS Win 11 Pro", baseDict)).toBe("ms win11pro");
    expect(normalizeQuery("MS Win 11 Home", baseDict)).toBe("ms win11home");
    expect(normalizeQuery("MS W11P", baseDict)).toBe("ms win11pro");
    expect(normalizeQuery("KB MS WIN 11 PRO", baseDict)).toBe("keyboard mouse win11pro");
    expect(normalizeQuery("8 Port 10/100 Switch", baseDict)).toBe("8 port fast-ethernet switch");
    expect(normalizeQuery("5 Port 10/100/1000Mbps Switch", baseDict)).toBe("5 port gigabit switch");
    expect(normalizeQuery("1 ms MPRT monitor", baseDict)).toBe("1ms mprt monitor");
    expect(normalizeQuery("Stereo MS headset", baseDict)).toBe("stereo ms headset");
    expect(normalizeQuery("KB MS combo", baseDict)).toBe("keyboard mouse combo");
    expect(normalizeQuery("6641 ink", baseDict)).toBe("6641 ink");
    expect(normalizeQuery("6642 ink", baseDict)).toBe("6642 ink");
    expect(normalizeQuery("USB 3.0 3m cable", baseDict)).toBe("usb3 3m cable");
    expect(normalizeQuery("2.4 GHz mouse", baseDict)).toBe("2.4ghz mouse");
    expect(normalizeQuery("USB C to lighting cable", baseDict)).toBe("usb-c to lightning cable");
    expect(normalizeQuery("Dell OP 7010 CI5-1245U", baseDict)).toBe(
      "dell optiplex 7010 cpu-tier-5 1245u"
    );
    expect(normalizeQuery("Dell LAT 5420 R7-7730U", baseDict)).toBe(
      "dell latitude 5420 cpu-tier-7 7730u"
    );
    expect(normalizeQuery("2m USB 3.0 - + .", baseDict)).toBe("2m usb3");
  });
});

describe("fuzzySearch golden accuracy and negative distractors", () => {
  const catalog = [
    { itemNo: "SW-MS365", raw: "MS OFFICE 365 FAMILY 6 USER" },
    { itemNo: "MS-OFF-1", raw: "WIRELESS OFFICE MOUSE BLACK" },
    { itemNo: "MON-24", raw: '24" FHD 100HZ MONITOR' },
    { itemNo: "MON-27-1MS", raw: '27" QHD 144HZ 1 MS MPRT MONITOR' },
    { itemNo: "INK-6641", raw: "6641 BLACK 70ML INK BOTTLE" },
    { itemNo: "INK-6642", raw: "6642 CYAN 70ML INK BOTTLE" },
    { itemNo: "PSU-650", raw: "650W 80+ BRONZE POWER SUPPLY" },
    { itemNo: "PSU-750G", raw: "750W 80+ GOLD MODULAR PSU" },
    { itemNo: "PSU-850G", raw: "850W 80+ GOLD MODULAR PSU" },
    { itemNo: "CHG-65W", raw: "65W USB-C LAPTOP CHARGER" },
    { itemNo: "RAM-D4", raw: "8GB DDR4 3200MHZ SODIMM" },
    { itemNo: "RAM-D5", raw: "8GB DDR5 5600MHZ SODIMM" },
    { itemNo: "RAM-UD4", raw: "16GB DDR4 3200MHZ UDIMM" },
    { itemNo: "SSD-1TB", raw: "1TB M.2 NVME SSD" },
    { itemNo: "CAB-U3", raw: "2M USB 3.0 EXTENSION CABLE" },
    { itemNo: "CAB-N301", raw: "N301 MICRO USB CABLE 1M" },
    { itemNo: "CAB-LIG", raw: "2M USB-C TO LIGHTNING CABLE" },
    { itemNo: "RT-AX18", raw: "AX1800 DUAL BAND ROUTER" },
    { itemNo: "RT-AX15", raw: "AX1500 DUAL BAND ROUTER" },
    { itemNo: "UPS-1K", raw: "1000VA LINE INTERACTIVE UPS" },
    { itemNo: "UPS-2K", raw: "2000VA LINE INTERACTIVE UPS" },
    { itemNo: "KBC-MK120", raw: "LOGITECH MK120 KB MS COMBO" },
    { itemNo: "INK-M1120", raw: "BLACK INK FOR M1120 PRINTER" },
    { itemNo: "LAP-R5", raw: "RYZEN 5 7520U 8GB 512GB W11H" },
    { itemNo: "LAP-CI5", raw: "CI5-1245U 16GB 512GB W11P" },
    { itemNo: "KB-RD", raw: "REDRAGON MECHANICAL KEYBOARD" },
  ].map((it) => ({ ...it, norm: normalizeQuery(it.raw, baseDict) }));

  function search(q: string): string[] {
    const prep = prepareSearchQuery(q, baseDict);
    return catalog
      .filter((it) => fuzzyMatchScore(q, it.itemNo, it.norm, it.raw, baseDict, prep) > 0)
      .map((it) => it.itemNo);
  }

  it.each<[string, string[]]>([
    ["ms office", ["SW-MS365"]],
    ["1ms 27 monitor", ["MON-27-1MS"]],
    ["24 inch fhd monitor", ["MON-24"]],
    ["6641 ink", ["INK-6641"]],
    ["6642 ink", ["INK-6642"]],
    ["power supply 650w", ["PSU-650"]],
    ["750w gold psu", ["PSU-750G"]],
    ["ddr4 8gb sodimm", ["RAM-D4"]],
    ["udimm ddr4", ["RAM-UD4"]],
    ["usb 3.0 cable", ["CAB-U3"]],
    ["usb-c to lighting", ["CAB-LIG"]],
    ["ax1800 router", ["RT-AX18"]],
    ["1000va ups", ["UPS-1K"]],
    ["mk120", ["KBC-MK120"]],
    ["logitec kb ms combo", ["KBC-MK120"]],
    ["reddragon keyboard", ["KB-RD"]],
    ["i5 16gb", ["LAP-CI5"]],
    ["r5 512gb", ["LAP-R5", "LAP-CI5"]],
    ["non-existent-xyz-99999", []],
  ])("matches %s -> %j with zero irrelevant distractors", (query, expected) => {
    expect(search(query)).toEqual(expected);
  });
});
