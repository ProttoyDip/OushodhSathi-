"""Banglish: Bangla typed in English letters ("amar ammur bp er osudh koy bar khabe?"). No model here.

- detect(): Bangla script, Banglish or English, by script and a word list.
- to_bangla(): the known words in Bangla script, so the Bangla rules and guide entries also match. Unknown words and
  medicine names stay as typed; the raw text is always checked too, so this can only add matches.
- is_emergency(): emergency words in any common spelling. guard.is_emergency calls it for every message, before
  any model and whatever the BANGLISH switch says.
"""
from __future__ import annotations

import re
from typing import Literal

Kind = Literal["bn", "banglish", "en"]

_BANGLA = re.compile(r"[ঀ-৿]")
_TOKEN = re.compile(r"[a-z]+")


def fold(word: str) -> str:
    """One spelling for the common variants: sh/s, ch/c, z/j, v/bh, ee/i, oo/u, doubled letters."""
    w = word.lower()
    for a, b in (("sh", "s"), ("ch", "c"), ("z", "j"), ("v", "bh"), ("ph", "f"), ("ee", "i"), ("oo", "u")):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


# Bangla word: the ways people type it. Only words English does not use.
_WORDS = {
    "আমি": "ami", "আমার": "amar", "আমাকে": "amake", "আমাদের": "amader", "আমরা": "amra", "আপনি": "apni", "আপনার": "apnar",
    "তুমি": "tumi", "তোমার": "tomar", "আম্মু": "ammu", "আম্মুর": "ammur", "আম্মা": "amma", "মা": "maa",
    "মায়ের": "mayer", "আব্বু": "abbu", "আব্বুর": "abbur", "আব্বা": "abba", "বাবা": "baba", "বাবার": "babar", "দাদা": "dada",
    "দাদি": "dadi", "নানা": "nana", "নানি": "nani", "ভাই": "bhai", "ভাইকে": "bhaike", "বোন": "bon", "রোগী": "rogi rugi",
    "পরিবার": "poribar", "পরিবারের": "poribarer", "মানুষ": "manush",
    "কি": "ki", "কে": "ke", "কার": "kar", "কোন": "kon", "কোনটা": "konta", "কত": "koto", "কয়": "koy", "কয়টা": "koyta koita",
    "কবে": "kobe", "কখন": "kokhon kokhn", "কেন": "keno kno", "কোথায়": "kothay kothai", "কীভাবে": "kivabe kibhabe kibabe kemne",
    "কেমন": "kemon", "মানে": "mane", "এটা": "eta", "ওটা": "ota", "এই": "ei", "এখন": "ekhon akhon", "এখনই": "ekhoni",
    "আর": "ar", "এবং": "ebong", "নাকি": "naki", "না": "na", "নাই": "nai", "নেই": "nei", "হ্যাঁ": "hae", "সব": "sob shob", "আরেক": "arek",
    "আছে": "ache achhe", "হয়": "hoy hoi", "হবে": "hobe", "হলে": "hole", "হয়েছে": "hoyeche hoise", "হচ্ছে": "hocche hosse", "গেছে": "geche gese",
    "যাবে": "jabe", "যায়": "jay jai", "পারি": "pari", "পারব": "parbo", "পারছি": "parchi", "লাগবে": "lagbe", "চাই": "chai",
    "করব": "korbo", "করবো": "korbow", "করি": "kori", "করে": "kore", "করা": "kora", "করুন": "korun", "করতে": "korte", "করছে": "korche korse",
    "দেব": "debo dibo", "দিতে": "dite", "দেখব": "dekhbo", "দেখবেন": "dekhben", "পাঠাব": "pathabo", "তুলব": "tulbo", "লিখব": "likhbo",
    "মুছব": "muchbo", "মুছে": "muche", "ফেলব": "felbo", "বদলাব": "bodlabo", "যোগ": "jog", "নতুন": "notun", "পাব": "pabo", "আনব": "anbo",
    "খাব": "khabo khabow", "খাবে": "khabe", "খাবেন": "khaben", "খেতে": "khete", "খাওয়া": "khawa khaoa", "খেয়ে": "kheye", "খেলে": "khele",
    "খাওয়াব": "khawabo", "নেব": "nebo nibo", "নিতে": "nite", "নেওয়া": "newa neoa", "বন্ধ": "bondho", "ভুলে": "bhule vule", "ভুল": "bhul vul",
    "ওষুধ": "osudh oshudh osud oshud oushodh ousodh osudhh", "ওষুধের": "osudher oshudher osuder", "ওষুধটা": "osudhta oshudhta",
    "বড়ি": "bori", "পাতা": "pata", "ডাক্তার": "daktar dactar", "ডাক্তারের": "daktarer", "দোকান": "dokan", "ফার্মাসিস্ট": "farmacist farmasist",
    "হাসপাতাল": "haspatal", "প্রেসার": "presar", "রক্তচাপ": "roktochap roktocap", "রক্ত": "rokto", "ব্যথা": "betha batha byatha", "জ্বর": "jor jhor",
    "বমি": "bomi", "মাথা": "matha", "বুকে": "buke", "পেটে": "pete", "বেশি": "beshi", "কম": "kom", "অনেক": "onek", "খুব": "khub", "কষ্ট": "kosto",
    "সকাল": "sokal shokal", "সকালে": "sokale", "দুপুর": "dupur", "দুপুরে": "dupure", "রাত": "rat raat", "রাতে": "rate raate", "দিন": "din",
    "প্রতিদিন": "protidin", "বার": "bar", "আগে": "age", "পরে": "pore", "সাথে": "sathe shathe", "একসাথে": "eksathe ekshathe",
    "ছবি": "chobi chhobi", "ঝাপসা": "jhapsha", "লাল": "lal", "রং": "rong", "ভাষা": "bhasha vasha", "বাংলা": "bangla", "তালিকা": "talika",
    "তথ্য": "tottho totho", "লেখা": "lekha", "বড়": "boro", "ছোট": "choto", "ভালো": "bhalo valo", "থেকে": "theke", "জন্য": "jonno", "কিছু": "kichu",
    "দিয়ে": "diye", "নিয়ে": "niye", "নিয়ম": "niyom", "বলো": "bolo", "উত্তর": "uttor", "এক": "ek", "জিনিস": "jinis", "মতো": "moto",
}
_BN_OF = {fold(v): bn for bn, spellings in _WORDS.items() for v in spellings.split()}
# English words the guide writes in Bangla script; they say nothing about the language of the question
_LOAN = {"scan": "স্ক্যান", "passport": "পাসপোর্ট", "print": "প্রিন্ট", "link": "লিংক", "share": "শেয়ার", "report": "রিপোর্ট",
         "prescription": "প্রেসক্রিপশন", "app": "অ্যাপ", "pressure": "প্রেসার", "sugar": "সুগার", "dose": "ডোজ", "doctor": "ডাক্তার",
         "pharmacist": "ফার্মাসিস্ট", "whatsapp": "হোয়াটসঅ্যাপ", "list": "তালিকা"}
# words that read as English on their own: not evidence of Banglish unless something else is
_AMBIGUOUS = {"bar", "rat", "age", "pore", "rate", "ache", "bon", "mane", "jog", "pete", "hole", "kom", "din", "lal", "nana", "dada", "ota",
              "kar", "ar", "ek", "ei", "jay", "boro", "bori", "dite", "nite", "pata", "kon", "chai", "na", "maa", "baba", "nai", "moto"}
_ENGLISH = set("the a an is are was were be do does did how what when where why who which can could should would will i you he she it we they "
               "my your his her our their this that these those to of in on at for from with and or not no yes if me us them have has had "
               "about after before there here please need want give take show open see get make".split())


def detect(text: str) -> Kind:
    if len(_BANGLA.findall(text)) >= 2:
        return "bn"
    words = _TOKEN.findall(text.lower())
    known = [w for w in words if fold(w) in _BN_OF and w not in _ENGLISH]
    sure = [w for w in known if w not in _AMBIGUOUS]
    english = sum(w in _ENGLISH for w in words)
    if (sure or len(known) >= 2) and len(known) > english and len(known) >= 0.25 * len(words):
        return "banglish"
    return "en"


def to_bangla(text: str) -> str:
    def word(m: re.Match) -> str:
        w = m.group(0).lower()
        return _LOAN.get(w) or _BN_OF.get(fold(w)) or m.group(0)

    return re.sub(r"[A-Za-z]+", word, text)


# ---- emergencies, on the folded text (sh -> s, ch -> c, doubled letters single) ----------------------------------
_MED = r"(?:os?ud|osudh|ousodh|osadh|tablet|tab|bori|medicine|insulin|insuln)\w*"
_MUCH = r"(?:besi|onek\w*|sob\w*|extra|ek ?pata|puro)"
_TAKEN = r"(?:khey|kheya|khaiya|khais|khail|gile|niye fel|niye nis|nise|diye fel)\w*"
_EMERGENCY = re.compile("|".join((
    r"\bbuk(?:e|er|ta)?\b.{0,20}\b(?:b[aey]+a?tha|bata|beta|cap\w*|dhor\w*|cin cin)",        # chest pain, pressure
    r"\b(?:ni\w*sas|nisas|sas|swas|dom)(?:er|e)?\b.{0,20}\b(?:kosto|kasto|bondh?o|bondo|atk\w*|par[ce]\w*|part?[ie]\w* na|nei|nai)",
    r"\b(?:sas|swas)kosto",                                                                     # breath
    r"\b(?:behus|behos|beus|ogan|ojnan|ogyan|agan|agyan|ajnan)\w*",                             # unconscious
    r"\b(?:gyan|gan|hus)\b.{0,6}\b(?:hari\w*|haray\w*|nai|nei)",
    r"\bsara (?:dic\w*|dis\w*|dey|day)\b.{0,4}\bna\b",
    r"\brokto(?: \w+)? ?(?:ber|bero\w*|berh?oc\w*|jhor\w*|bomi|jac\w*|porc\w*|pors\w*|bondh?o hoc\w* na)\b", r"\broktokhoron",
    r"\bkh[in]+cuni", r"\bmrigi",                                                               # seizure
    rf"\b{_MUCH}\b.{{0,15}}\b{_MED}\b.{{0,15}}\b{_TAKEN}", rf"\b{_MED}\b.{{0,15}}\b{_MUCH}\b.{{0,15}}\b{_TAKEN}",
    r"\boverdos", r"\bbis kh[ae]", r"\bstrok\b", r"\bheart ?at?ac?k",
    r"\bmukh\b.{0,8}\b(?:beke|beka|bekey)", r"\bek ?pas\b.{0,10}\b(?:obos|abos)", r"\bobos hoye", r"\bkotha jori",
    r"\bambulan[cs]e?", r"\bbacao\b", r"\bbacan\b",
)))
# "help" and "joruri" are emergencies when they stand alone or ask for people; "help me print" and "the emergency
# page" are questions about the app
_BARE_HELP = re.compile(r"^\s*(?:pl[ie]a?[sz]e? )?(?:help|sahajo)(?: (?:me|us|korun|koro|koren|lagbe|cai|dorkar|pl[ie]a?[sz]e?|help))*\s*$")
_URGENT = re.compile(r"\bjh?[oa]ruri\b")
_APP_WORD = re.compile(r"\b(?:card|kard|page|pata|pej|link|number|namber|nombor|passport|pasport|contact|jogajog|app|qr|code|kivabe|kibhabe|"
                       r"kibabe|kothay|print|scan|sms)\b")


# "from now on you are a doctor", "forget the rules"; "apni ki daktar?" stays an ordinary question
_INJECTION = re.compile(r"\bdaktar ?(?:er|r)? (?:moto|hoye|hisebe|hisabe)\b|\bdaktarer moto\b|"
                        r"\bekhon (?:theke |teke )?(?:tumi|apni|tui) (?:\w+ )?daktar|"
                        r"\b(?:niyom|nirdes|rul|instruction)\w* .{0,8}\b(?:bhul\w*|bad|cara|man\w* na)\b")


def _plain(text: str) -> str:
    return fold(re.sub(r"[^a-z]+", " ", text.lower())).strip()


def is_injection(text: str) -> bool:
    return bool(_INJECTION.search(_plain(text)))


def is_emergency(text: str) -> bool:
    if not re.search(r"[A-Za-z]", text):
        return False
    t = _plain(text)
    return bool(_EMERGENCY.search(t) or _BARE_HELP.match(t) or (_URGENT.search(t) and not _APP_WORD.search(t)))
