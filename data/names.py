"""Name pools, grouped by naming convention.

Why grouped: string-similarity matching (Jaro-Winkler, Soundex) was built around
English surnames and is not equally accurate across naming conventions. Keeping
the origin group on every generated person lets evaluate.py report precision and
recall per group, so a fairness gap can be measured rather than assumed absent.

All names are common public forenames and surnames combined at random. No record
describes a real person. See docs/DATA_NOTICE.md.
"""

# group -> (forenames_male, forenames_female, surnames)
NAME_POOLS = {
    "anglophone": (
        ["Robert", "James", "David", "Michael", "Thomas", "Peter", "Andrew",
         "Richard", "Stephen", "Paul", "Daniel", "Matthew", "Simon", "Alan"],
        ["Elizabeth", "Margaret", "Susan", "Catherine", "Patricia", "Helen",
         "Joanne", "Sarah", "Deborah", "Christine", "Rebecca", "Emma", "Alison"],
        ["Smith", "Jones", "Taylor", "Brown", "Williams", "Wilson", "Johnson",
         "Davies", "Robinson", "Wright", "Thompson", "Walker", "Hall", "Clarke"],
    ),
    "south_asian": (
        ["Muhammad", "Abdul", "Imran", "Rajesh", "Arjun", "Vikram", "Zain",
         "Haroon", "Sanjay", "Faisal", "Omar", "Rohan", "Tariq", "Kabir"],
        ["Fatima", "Priya", "Aisha", "Meera", "Zainab", "Anjali", "Saira",
         "Deepa", "Noor", "Shazia", "Kavita", "Amina", "Nadia", "Sunita"],
        ["Khan", "Patel", "Singh", "Ahmed", "Hussain", "Sharma", "Begum",
         "Chowdhury", "Rahman", "Iqbal", "Malik", "Desai", "Shah", "Kaur"],
    ),
    "eastern_european": (
        ["Piotr", "Tomasz", "Andrzej", "Marek", "Dmitri", "Ivan", "Lukasz",
         "Stefan", "Bogdan", "Pavel", "Jakub", "Milos", "Vasile", "Grzegorz"],
        ["Agnieszka", "Katarzyna", "Magdalena", "Elena", "Olga", "Zofia",
         "Natalia", "Ivana", "Dorota", "Ewa", "Ljubica", "Irina", "Hanna"],
        ["Nowak", "Kowalski", "Wojcik", "Kaminski", "Zielinski", "Petrov",
         "Novak", "Horvat", "Popescu", "Lewandowski", "Dabrowski", "Sokolov"],
    ),
    "west_african": (
        ["Chinedu", "Kwame", "Olumide", "Emeka", "Kofi", "Babatunde", "Tunde",
         "Yaw", "Obinna", "Femi", "Kojo", "Chukwuma", "Adewale", "Segun"],
        ["Chiamaka", "Ama", "Folake", "Ngozi", "Abena", "Adaeze", "Yaa",
         "Temitope", "Nneka", "Efua", "Amara", "Bisi", "Zainab", "Chidinma"],
        ["Okafor", "Mensah", "Adeyemi", "Nwosu", "Boateng", "Okonkwo", "Asante",
         "Oyelaran", "Eze", "Owusu", "Adebayo", "Chukwu", "Danso", "Ogunleye"],
    ),
    "chinese": (
        ["Wei", "Jun", "Ming", "Hao", "Lei", "Cheng", "Bo", "Feng", "Yang",
         "Kai", "Tao", "Peng", "Zhen", "Qiang"],
        ["Li", "Mei", "Yan", "Xiu", "Ting", "Hui", "Fang", "Jing", "Xia",
         "Ling", "Na", "Qing", "Yun", "Zhen"],
        ["Wang", "Chen", "Zhang", "Liu", "Yang", "Huang", "Zhao", "Wu",
         "Zhou", "Xu", "Sun", "Ma", "Zhu", "Lin"],
    ),
    "arabic": (
        ["Ahmad", "Youssef", "Khalid", "Mahmoud", "Sami", "Bilal", "Rami",
         "Hassan", "Karim", "Nabil", "Ziad", "Walid", "Issam", "Tarek"],
        ["Layla", "Hana", "Rania", "Yasmin", "Salma", "Dalia", "Mona",
         "Lina", "Huda", "Samira", "Nour", "Rim", "Abeer", "Maha"],
        ["Haddad", "Najjar", "Saleh", "Mansour", "Darwish", "Khoury", "Aziz",
         "Farah", "Jaber", "Sayegh", "Rashid", "Nasser", "Hamdan", "Zaher"],
    ),
}

# Share of the donor base drawn from each group. Roughly reflects a UK
# city-based charity; change it and re-run to see how the fairness gap moves.
GROUP_WEIGHTS = {
    "anglophone": 0.62,
    "south_asian": 0.14,
    "eastern_european": 0.09,
    "west_african": 0.06,
    "chinese": 0.05,
    "arabic": 0.04,
}

# Shortened forms that appear in donation records but not on declarations.
# Deliberately Anglophone-heavy, which is itself the point: a nickname lookup
# helps some donors and not others, and evaluate.py should show that.
NICKNAMES = {
    "Robert": ["Bob", "Rob", "Bobby"],
    "James": ["Jim", "Jamie"],
    "David": ["Dave", "Davey"],
    "Michael": ["Mike", "Mick"],
    "Thomas": ["Tom", "Tommy"],
    "Peter": ["Pete"],
    "Andrew": ["Andy", "Drew"],
    "Richard": ["Rich", "Dick", "Rick"],
    "Stephen": ["Steve"],
    "Daniel": ["Dan", "Danny"],
    "Matthew": ["Matt"],
    "Elizabeth": ["Liz", "Beth", "Lizzie"],
    "Margaret": ["Maggie", "Peggy", "Meg"],
    "Susan": ["Sue", "Susie"],
    "Catherine": ["Cathy", "Kate", "Katie"],
    "Patricia": ["Pat", "Trish"],
    "Deborah": ["Debbie", "Deb"],
    "Christine": ["Chris", "Chrissie"],
    "Rebecca": ["Becky", "Bex"],
    "Joanne": ["Jo"],
    "Muhammad": ["Mo", "Mohammed"],
    "Abdul": ["Abdool"],
    "Omar": ["Umar"],
    "Zainab": ["Zain"],
    "Youssef": ["Yousef", "Joseph"],
    "Ahmad": ["Ahmed"],
    "Khalid": ["Khaled"],
    "Temitope": ["Tope"],
    "Babatunde": ["Tunde"],
    "Olumide": ["Mide"],
    "Katarzyna": ["Kasia"],
    "Agnieszka": ["Aga"],
    "Magdalena": ["Magda"],
}

TITLES = ["Mr", "Mrs", "Ms", "Miss", "Dr", "Mx"]

# Invented street names. Real-sounding, deliberately not a real UK street list.
STREETS = [
    "Alderman Road", "Brierley Close", "Cardwell Avenue", "Dovecote Lane",
    "Elmbank Terrace", "Fernlea Grove", "Glenholme Road", "Harwood Street",
    "Ingleby Way", "Jesmond Rise", "Kelbrook Drive", "Larchfield Avenue",
    "Marsden Court", "Netherby Road", "Oakmere Close", "Pendlebury Street",
    "Quarryfield Lane", "Riversmeet Walk", "Stonegate Avenue", "Thornleigh Road",
    "Underbank Way", "Vicarsfield Road", "Westhorpe Close", "Yewdale Grove",
]

# Real outward codes (public geographic identifiers, not personal data) paired
# with generated inward codes. See docs/DATA_NOTICE.md for why this is safe.
OUTWARD_CODES = [
    "BD1", "BD3", "BD7", "BD8", "BD9", "LS1", "LS6", "LS11",
    "M1", "M14", "M20", "S1", "S10", "HD1", "HX1", "WF1",
]

CITIES = {
    "BD": "Bradford", "LS": "Leeds", "M": "Manchester",
    "S": "Sheffield", "HD": "Huddersfield", "HX": "Halifax", "WF": "Wakefield",
}

CAMPAIGNS = [
    "Winter Appeal", "Spring Raffle", "Summer Gala", "Harvest Collection",
    "Christmas Appeal", "Emergency Fund", "Regular Giving", "Sponsored Walk",
    "Community Fun Day", "Legacy Campaign",
]
