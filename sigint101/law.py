# ABOUTME: Primary US radio and communications law references for the /law quick-reference page.
# ABOUTME: Teaches law as knowledge (D16), citing each statute, rule, or case behind M5's cards.

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LawSection:
    """One authority behind the course's legal rules, shown on /law."""

    id: str
    title: str
    cite: str
    summary: str
    url: str


# Mirrors M5's explain caution and states clearly that the page teaches principles, not counsel.
LAW_CAUTION = (
    "Specifics vary by country and, for listening, by state — treat this as the shape of the law, "
    "not legal advice; check your state and local rules before you rely on it."
)

LAW_SECTIONS: tuple[LawSection, ...] = (
    LawSection(
        id="wiretap-open",
        title="Listening to open broadcasts, aircraft, ships, and public safety",
        cite="18 USC 2511(2)(g)(i)-(ii)",
        summary=(
            "Under the federal Wiretap Act, it is not unlawful to receive electronic "
            "communications readily accessible to the general public, or radio transmissions "
            "intended for the public, from marine or aeronautical communications systems, or "
            "from unencrypted government, police, fire, or public-safety systems. Some states "
            "restrict mobile scanners in vehicles."
        ),
        url="https://www.govinfo.gov/app/details/USCODE-2023-title18/USCODE-2023-title18-partI-chap119-sec2511",
    ),
    LawSection(
        id="wiretap-limits",
        title="Encryption, cellular calls, and commercial pagers",
        cite="18 USC 2510(12)(B), 2510(16)(A)/(D), 2511(1)(a)",
        summary=(
            "Scrambled or encrypted transmissions and common-carrier traffic (phone calls and "
            "commercial text/numeric pagers; only tone-only pagers are carved out) do not count "
            "as readily accessible to the general public. Intentionally intercepting or "
            "decrypting them is a federal offence on its own — which is why this console shows "
            "POCSAG framing and withholds the words."
        ),
        url="https://www.govinfo.gov/app/details/USCODE-2023-title18/USCODE-2023-title18-partI-chap119-sec2510",
    ),
    LawSection(
        id="joffe-wifi",
        title="Wi-Fi payload (Joffe v. Google)",
        cite="Joffe v. Google, Inc., 746 F.3d 920 (9th Cir. 2013)",
        summary=(
            "Being unencrypted does not, by itself, make Wi-Fi payload public. In its amended "
            "opinion, the Ninth Circuit held that Wi-Fi payload data (emails, passwords, images, "
            "documents) is not a 'radio communication' — a predominantly auditory broadcast — "
            "under 18 USC 2510(16), so the unencrypted-radio definition does not bring it into "
            "the 18 USC 2511(2)(g)(i) exemption. That appeal affirmed the denial of Google's "
            "motion to dismiss, so the claim went forward; it did not decide liability (the "
            "Supreme Court denied review in 2014 and the suit later settled), binds only the "
            "Ninth Circuit, and never decided whether beacon metadata (SSID, MAC, signal, "
            "channel) is covered."
        ),
        url="https://cdn.ca9.uscourts.gov/datastore/general/2013/12/27/11-17483_opinion122713.pdf",
    ),
    LawSection(
        id="divulge-605",
        title="Using or publishing private radio interceptions",
        cite="47 USC 605(a)",
        summary=(
            "The Communications Act bars divulging, publishing, or using the existence or "
            "contents of private radio communications you are not authorised to receive, while "
            "carving out broadcasts for the general public, amateur traffic, and distress calls."
        ),
        url="https://www.govinfo.gov/app/details/USCODE-2023-title47/USCODE-2023-title47-chap5-subchapVI-sec605",
    ),
    LawSection(
        id="tx-licence",
        title="Transmitting requires a licence or rule authority",
        cite="47 USC 301; 47 CFR 97.5(a)",
        summary=(
            "Operating radio transmitting apparatus in the US requires an FCC licence unless a "
            "specific rule authorizes licence-free operation. On the amateur bands, the station "
            "must be under the control of a licensed amateur operator before keying up."
        ),
        url="https://www.govinfo.gov/app/details/USCODE-2023-title47/USCODE-2023-title47-chap5-subchapIII-partI-sec301",
    ),
    LawSection(
        id="part15-ism",
        title="Licence-free 915 MHz ISM (Part 15) and waveform rules",
        cite="47 CFR 15.247(a)(2), (b)(3); 15.249",
        summary=(
            "Compliant Part 15 equipment may transmit without an individual licence inside its "
            "power, antenna, region, and no-interference limits. On 902-928 MHz, single-channel "
            "250 kHz presets (LongFast) fall under 15.249 (50 mV/m at 3 m, ~0.75 mW EIRP), while "
            "500 kHz digital modulation (Long Turbo) can satisfy the 15.247(a)(2) bandwidth rule "
            "toward the 1 W limit in 15.247(b)(3)."
        ),
        url="https://www.ecfr.gov/current/title-47/section-15.247",
    ),
    LawSection(
        id="part95-prs",
        title="Shared UHF walkie-talkies: FRS versus GMRS",
        cite="47 CFR 95.305, 95.1705",
        summary=(
            "Personal Radio Services let compliant FRS handhelds transmit without an individual "
            "licence (95.305), whereas operating a GMRS station on the same 462 MHz channels "
            "(higher power, detachable antennas, repeaters) requires a valid individual GMRS "
            "licence (95.1705)."
        ),
        url="https://www.ecfr.gov/current/title-47/section-95.1705",
    ),
    LawSection(
        id="scanner-15121",
        title="Owning a wideband SDR receiver",
        cite="47 CFR 15.121",
        summary=(
            "The cellular-band scanner rule governs which scanning receivers may be certified "
            "and marketed in the US; it does not outlaw owning a general-purpose receiver or SDR "
            "for lawful passive listening."
        ),
        url="https://www.ecfr.gov/current/title-47/section-15.121",
    ),
    LawSection(
        id="wiretap-subcarrier",
        title="FM subcarriers and subsidiary radio signals",
        cite="18 USC 2510(16)(C); 18 USC 2511(2)(g)(ii)(I)",
        summary=(
            "With respect to a radio communication, 18 USC 2510(16)(C) excludes a communication "
            "carried on a subcarrier or other signal subsidiary to a radio transmission from that "
            "section's 'readily accessible to the general public' definition. Separately, 18 USC "
            "2511(2)(g)(ii)(I) excepts intercepting any radio communication transmitted by any "
            "station for the use of the general public."
        ),
        url=(
            "https://www.govinfo.gov/content/pkg/USCODE-2023-title18/html/"
            "USCODE-2023-title18-partI-chap119-sec2510.htm"
        ),
    ),
    LawSection(
        id="part15-eavesdrop",
        title="Part 15 prohibition against eavesdropping",
        cite="47 CFR 15.9",
        summary=(
            "Except for lawful law-enforcement operations, FCC Part 15 bars using a Part 15 "
            "device, directly or indirectly, to overhear or record the private conversations of "
            "others unless every party to the conversation authorizes it. The rule targets "
            "private conversations rather than unencrypted environmental sensor telemetry."
        ),
        url="https://www.ecfr.gov/current/title-47/section-15.9",
    ),
    LawSection(
        id="service-aviation-marine",
        title="Marine and aeronautical radio systems",
        cite=(
            "18 USC 2511(2)(g)(ii)(IV), 2510(16); Joffe v. Google, Inc., 746 F.3d 920 "
            "(9th Cir. 2013); 47 USC 605(a); 47 CFR 87.18, 80.13"
        ),
        summary=(
            "Under 18 USC 2511(2)(g)(ii)(IV), it is not unlawful under chapter 119 or chapter 121 "
            "of Title 18 to intercept any radio communication transmitted by any marine or "
            "aeronautical communications system. Whether non-auditory aeronautical digital text "
            "qualifies as a Title 18 'radio communication' is unsettled: in Joffe v. Google, Inc., "
            "746 F.3d 920 (9th Cir. 2013), the Ninth Circuit's amended opinion read that phrase "
            "in 18 USC 2510(16) as a predominantly auditory broadcast when excluding Wi-Fi "
            "payloads, and no court has decided ACARS. Separately, 47 USC 605(a) still bars "
            "divulging or publishing unauthorized radio interceptions, or using them for one's "
            "own benefit or the benefit of another not entitled thereto; its marine and aviation "
            "carve-out covers distress communications, not routine traffic. FCC Parts 87 and 80 "
            "(47 CFR 87.18, 80.13) govern FCC station licensing for aviation and maritime "
            "stations (individually, by fleet, or by rule for qualifying domestic aircraft and "
            "ships), not passive reception."
        ),
        url=(
            "https://www.govinfo.gov/content/pkg/USCODE-2023-title18/html/"
            "USCODE-2023-title18-partI-chap119-sec2511.htm"
        ),
    ),
    LawSection(
        id="mesh-encryption",
        title="Mesh default channels and published encryption keys",
        cite=(
            "18 USC 2511(1)(a), 2511(2)(g)(i), 2510(16)(A); "
            "Joffe v. Google, Inc., 746 F.3d 920 (9th Cir. 2013); "
            "47 CFR 15.9; 47 USC 605(a)"
        ),
        summary=(
            "Under 18 USC 2511(1)(a), intentionally intercepting an electronic communication is "
            "unlawful unless an exception applies, and 18 USC 2511(2)(g)(i) excepts under "
            "chapters 119 and 121 intercepting an electronic communication made through an "
            "electronic communication system configured so that such electronic communication is "
            "readily accessible to the general public. With respect to a radio communication, "
            "18 USC 2510(16)(A) excludes a communication that is scrambled or encrypted from that "
            "section's 'readily accessible to the general public' definition. In Joffe v. Google, "
            "Inc., 746 F.3d 920 (9th Cir. 2013), the Ninth Circuit's amended opinion decided that "
            "the unencrypted Wi-Fi payloads at issue were not a 'radio communication' — read as a "
            "predominantly auditory broadcast — under 18 USC 2510(16); applying that reasoning to "
            "default-channel mesh text is an inference, and whether AES with a software-published "
            "shared key (such as Meshtastic's 'AQ==') counts as 'scrambled or encrypted' under 18 "
            "USC 2510(16)(A) is a separate open question. Separately, except for lawful "
            "law-enforcement operations, 47 CFR 15.9 bars using a Part 15 device, directly or "
            "indirectly, to overhear or record the private conversations of others without "
            "authorization from all parties; applying it to default-channel mesh text turns on "
            "whether that use overhears or records a private conversation. Under 47 USC 605(a), "
            "divulging or publishing unauthorized, nonpublic radio interceptions, or using them "
            "for one's own benefit or for the benefit of another not entitled thereto, is "
            "prohibited separately from mere passive reception."
        ),
        url=(
            "https://www.govinfo.gov/content/pkg/USCODE-2023-title18/html/"
            "USCODE-2023-title18-partI-chap119-sec2510.htm"
        ),
    ),
    LawSection(
        id="allocations-2106",
        title="US band allocations (allocation context, not reception law)",
        cite="47 CFR 2.106, 2.105; NTIA Manual ch. 4 (4.1.2\u20134.1.3)",
        summary=(
            "The US Table of Frequency Allocations in 47 CFR 2.106 (explained in 47 CFR 2.105) "
            "records which radiocommunication services are allocated to each frequency band on a "
            "Federal (NTIA-administered) or non-Federal (FCC-administered) basis, exclusive or "
            "shared, with informational cross-references to FCC rule parts; Part 15 devices are "
            "not based on allocated radio services. In the NTIA Manual (Redbook, ch. 4, "
            "4.1.2\u20134.1.3), the United States Table shows national allocation planning and "
            "the Federal Table guides frequency assignments to federal radio stations. Neither "
            "47 CFR 2.106 nor the NTIA table decides whether passively receiving or decoding a "
            "signal is lawful \u2014 reception lawfulness comes from separate statutes and rules "
            "such as 18 USC 2510\u20132511, 47 USC 605(a), and 47 CFR 15.9."
        ),
        url="https://www.ecfr.gov/current/title-47/section-2.106",
    ),
    LawSection(
        id="wiretap-amateur",
        title="Amateur, CB, and GMRS bands (including amateur images)",
        cite=(
            "18 USC 2511(2)(g)(ii)(III), 2511(2)(g)(i), 2510(16); "
            "Joffe v. Google, Inc., 746 F.3d 920 (9th Cir. 2013); "
            "47 USC 605(a); 47 CFR 97.5(a), 97.207, 97.301(a), 97.305(c)(5)(i)"
        ),
        summary=(
            "Under 18 USC 2511(2)(g)(ii)(III), it is not unlawful under chapter 119 or chapter "
            "121 of Title 18 to intercept any radio communication transmitted by a station "
            "operating on an authorized frequency within the bands allocated to the amateur, "
            "citizens band, or general mobile radio services. In Joffe v. Google, Inc., 746 F.3d "
            "920 (9th Cir. 2013), the Ninth Circuit's amended opinion decided that the unencrypted "
            "Wi-Fi payloads at issue were not a 'radio communication' \u2014 read as a "
            "predominantly auditory broadcast, noting television's visual component \u2014 under "
            "18 USC 2510(16) and pointed to the same phrase in 2511(2)(g)(ii)(III); applying that "
            "reasoning to a visual amateur SSTV image is an inference, leaving open whether "
            "2511(2)(g)(ii)(III) or 2511(2)(g)(i)'s public-access configuration test governs. "
            "Separately, 47 USC 605(a) bars divulging or publishing unauthorized radio "
            "interceptions, or using them for one's own benefit or for the benefit of another not "
            "entitled thereto, and expressly does not apply to receiving, divulging, publishing, "
            "or utilizing the contents of any radio communication transmitted by an amateur radio "
            "station operator or a citizens band radio operator. FCC Part 97 governs amateur "
            "station licensing and transmission, not passive reception: 47 CFR 97.5(a) requires a "
            "person named in an amateur station license grant, or a person authorized by 97.107, "
            "to have physical control of the station apparatus before it transmits on amateur "
            "frequencies; 97.301(a) and 97.305(c)(5)(i) authorize 70 cm (420\u2013450 MHz) image "
            "transmissions, and 97.207 authorizes amateur space stations to transmit one-way "
            "communications on segments including 435\u2013438 MHz."
        ),
        url=(
            "https://www.govinfo.gov/content/pkg/USCODE-2023-title18/html/"
            "USCODE-2023-title18-partI-chap119-sec2511.htm"
        ),
    ),
)
