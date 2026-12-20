"""The matcher's own nickname dictionary.

Deliberately NOT imported from data/names.py.

The generator used its dictionary to CREATE the nicknames in the data. Handing
the matcher that same table would be leakage: it would resolve every nickname
in the dataset perfectly, and the reported score would describe a lookup that
cannot exist in production. A real charity buys or builds a list, and the list
is always an imperfect fit for its donors.

So this one is written independently, the way a public nickname list looks:

  * it covers names the generator never uses (Margaret, Katherine, Edward),
    because a real list is built for the whole population, not one dataset
  * it MISSES some the generator does use, so the matcher genuinely fails on
    a share of nickname cases rather than only appearing to
  * it is overwhelmingly Anglophone, which is the honest state of the
    publicly available lists

That last point is not an oversight to fix later. It is the mechanism behind
the fairness gap the evaluation measures. A donor called Muhammad who gives
as Mo, or Xiaoming who gives as Ming, gets no help from this feature, and the
evaluation has to be able to show that.
"""

from __future__ import annotations

# canonical -> short forms. Written from general knowledge of English given
# names, not from the generator's table.
_GROUPS: dict[str, list[str]] = {
    "robert": ["bob", "rob", "bobby", "robbie"],
    "james": ["jim", "jimmy", "jamie"],
    "david": ["dave", "davey"],
    "michael": ["mike", "mick", "micky"],
    "thomas": ["tom", "tommy"],
    "peter": ["pete"],
    "william": ["will", "bill", "billy", "willie"],
    "richard": ["rich", "rick", "dick", "richie"],
    "christopher": ["chris", "kit"],
    "daniel": ["dan", "danny"],
    "matthew": ["matt"],
    "anthony": ["tony", "ant"],
    "nicholas": ["nick", "nicky"],
    "benjamin": ["ben", "benny"],
    "samuel": ["sam", "sammy"],
    "joseph": ["joe", "joey"],
    "charles": ["charlie", "chuck", "chas"],
    "edward": ["ed", "eddie", "ted", "teddy"],
    "andrew": ["andy", "drew"],
    "stephen": ["steve", "stevie"],
    "steven": ["steve", "stevie"],
    "jonathan": ["jon", "jonny"],
    "john": ["johnny", "jack"],
    "timothy": ["tim", "timmy"],
    "gregory": ["greg"],
    "patrick": ["pat", "paddy"],
    "frederick": ["fred", "freddie"],
    "alexander": ["alex", "sandy", "xander"],
    "elizabeth": ["liz", "beth", "betty", "lizzie", "eliza"],
    "margaret": ["maggie", "peggy", "meg", "greta"],
    "katherine": ["kate", "katie", "kathy", "kit"],
    "catherine": ["cath", "cathy", "kate", "katie"],
    "jennifer": ["jen", "jenny"],
    "patricia": ["pat", "patty", "tricia"],
    "deborah": ["deb", "debbie"],
    "rebecca": ["becky", "becca", "bex"],
    "susan": ["sue", "susie"],
    "barbara": ["barb", "babs"],
    "victoria": ["vicky", "tori"],
    "alexandra": ["alex", "sandra", "lexi"],
    "stephanie": ["steph"],
    "christine": ["chris", "chrissy"],
    "christina": ["chris", "tina"],
    "pamela": ["pam"],
    "sandra": ["sandy"],
    "theresa": ["terri", "tess"],
    "teresa": ["terri", "tess"],
    "eleanor": ["ellie", "nell"],
    "charlotte": ["lottie", "charlie"],
    "amanda": ["mandy"],
    "nathaniel": ["nate", "nat"],
    "vincent": ["vince"],
    "lawrence": ["larry", "laurie"],
    "raymond": ["ray"],
    "ronald": ["ron", "ronnie"],
    "donald": ["don", "donny"],
    "albert": ["al", "bert"],
    "herbert": ["herb", "bert"],
    "philip": ["phil"],
    "phillip": ["phil"],
    "francis": ["frank", "fran"],
    "frances": ["fran", "franny"],
    "harold": ["harry", "hal"],
    "henry": ["harry", "hank"],
    "kenneth": ["ken", "kenny"],
    "leonard": ["len", "lenny"],
    "martin": ["marty"],
    "maxwell": ["max"],
    "oliver": ["ollie"],
    "russell": ["russ"],
    "terence": ["terry"],
    "walter": ["walt"],
    "zachary": ["zach", "zak"],
    "abigail": ["abby", "gail"],
    "angela": ["angie"],
    "bernadette": ["bernie"],
    "cynthia": ["cindy"],
    "danielle": ["dani"],
    "dorothy": ["dot", "dottie"],
    "gabrielle": ["gabby"],
    "gillian": ["gill"],
    "isabella": ["bella", "izzy"],
    "jacqueline": ["jackie", "jacqui"],
    "josephine": ["jo", "josie"],
    "judith": ["judy"],
    "kimberly": ["kim"],
    "melanie": ["mel"],
    "michelle": ["shelly"],
    "natalie": ["nat"],
    "penelope": ["penny"],
    "rosemary": ["rose", "rosie"],
    "samantha": ["sam", "sammy"],
    "veronica": ["ronnie"],
    "wendy": ["wen"],
    "yvonne": ["vonnie"],
}

# Flattened into an equivalence lookup: any form -> its canonical head.
_CANON: dict[str, str] = {}
for _head, _forms in _GROUPS.items():
    _CANON[_head] = _head
    for _f in _forms:
        # A short form can belong to several heads (Alex, Kate, Chris, Sam).
        # Keep the first head seen and rely on equivalent_names below, which
        # compares full sets rather than a single canonical label.
        _CANON.setdefault(_f, _head)

# form -> every head it can belong to.
_HEADS: dict[str, set[str]] = {}
for _head, _forms in _GROUPS.items():
    _HEADS.setdefault(_head, set()).add(_head)
    for _f in _forms:
        _HEADS.setdefault(_f, set()).add(_head)


def equivalent_names(a: str, b: str) -> bool:
    """True when two normalised first names are known variants of each other.

    Compares the SETS of names each form can stand for, rather than a single
    canonical label. "Kate" belongs to both Katherine and Catherine, and
    "Alex" to both Alexander and Alexandra; collapsing each to one head would
    make Kate/Catherine a miss purely because of dictionary ordering.
    """
    if not a or not b or a == b:
        return False
    ha, hb = _HEADS.get(a), _HEADS.get(b)
    if not ha or not hb:
        return False
    return bool(ha & hb)


def known(name: str) -> bool:
    """Whether the dictionary has any entry for this name at all.

    Used by the fairness evaluation: a name absent from the dictionary cannot
    benefit from the nickname feature, and that absence is not evenly spread
    across naming conventions.
    """
    return bool(name) and name in _HEADS


ENTRY_COUNT = len(_HEADS)
