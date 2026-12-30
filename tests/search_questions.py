"""Topic questions with known good answers, used by tests/search_check.py to score course search.

Each topic question has:
  best      courses a student should obviously see. At least one belongs in the results.
  on_topic  words (a regex) that show up in a course's name or description when it's really about this.
Written by hand from the course data in December 2026, spread across departments on purpose: search was first tuned on
CMSC courses only. To add one, append to the list; tests/test_search_check.py checks that it makes sense.
"""

TOPICS = [
    # ---- science
    ("which courses cover climate change?", "AOSC365 AOSC437 ANTH452 AREC454 AOSC360", r"climate|global warming"),
    ("classes about nutrition and healthy eating", "NFSC100 NFSC315 NFSC440 NFSC470", r"nutrition|diet|food"),
    ("I want to learn about black holes", "ASTR350", r"black hole|relativity"),
    ("classes on earthquakes and volcanoes", "GEOL200 GEOG140", r"earthquake|volcan|tectonic|seismic"),
    ("learn about bugs and insects", "BSCI120 BSCI337 BSCI481 BSCI144", r"insect|entomolog|arthropod"),
    ("genetics courses", "BSCI222 BSCI410 BSCI405", r"genetic|genom|\bgenes?\b"),
    ("courses about the ocean", "AOSC375 GEOL375 GEOG441 AOSC420", r"ocean|marine|coastal|\bsea\b"),
    ("is there life on other planets class", "ASTR380", r"astrobiolog|life in the universe|planet"),
    ("organic chemistry", "CHEM231 CHEM241 CHEM237", r"organic chem|organic compound|chemistry of carbon|synthesis"),
    ("taking care of horses", "ANSC232 ANSC105 ANSC330", r"horse|equine"),
    ("soil science", "ENST200 ENST414 ENST411 ENST421", r"\bsoils?\b"),
    ("bacteria and viruses", "BSCI223 BSCI283", r"microb|bacteria|virus|viral|pathogen|infect"),
    # ---- math, computing, engineering
    ("which courses cover machine learning?", "CMSC422 ENEE436 CMSC473", r"machine learning|deep learning|neural net|artificial intel"),
    ("intro to probability and statistics", "STAT100 STAT400", r"probabilit|statistic"),
    ("robotics classes", "ENME480 ENAE450 CMSC477 ENMT380", r"robot"),
    ("how do databases work", "CMSC424 INST327 INST123", r"database|\bsql\b|relational"),
    ("cybersecurity", "CMSC414 ENEE457", r"cyber|security|cryptograph"),
    ("designing apps people find easy to use", "CMSC434 INST362", r"usab|human-computer|user[- ](?:cent|exper|interf)|\bhci\b|interface"),
    ("quantum computing", "CMSC457 PHYS467 CMSC437 ENEE435", r"quantum"),
    ("making video games", "CMSC425 INST405", r"\bgames?\b"),
    ("airplane design", "ENAE481 ENAE491", r"aircraft|airplane|aerodynamic|flight"),
    ("renewable energy and solar power", "ENEE476 ENME436 ENST415 ENME425", r"renewable|solar|energy"),
    ("how bridges and buildings stay up", "ENCE353 ENCE453", r"structur"),
    ("mapping and GIS", "GEOG373 GEOG473", r"\bgis\b|geographic information|\bmaps?\b|mapping|cartograph|spatial"),
    # ---- business and economics
    ("marketing classes", "BMGT350 BMGT351 BMGT450 BMGT355", r"marketing|advertis|consumer"),
    ("how to invest in stocks", "BMGT343", r"invest|portfolio|securities|stock"),
    ("starting my own business", "BMGT461 BMGT382 BMGT289E", r"entrepreneur|start-?up|new venture"),
    ("accounting basics", "BMGT220 BMGT210 BMGT221", r"accounting"),
    ("supply chain and logistics", "BMGT372 BMGT375 BMGT475", r"supply chain|logistic"),
    ("learn to negotiate", "BMGT362 COMM425", r"negotiat|conflict"),
    ("game theory", "ECON414 GVPT390 CMSC474", r"game theor|strategic"),
    # ---- history, politics, society
    ("american civil war", "HIST355 HIST319Q HIST408K HIST200", r"civil war|reconstruction"),
    ("ancient rome", "HIST326 CLAS276 ARTH303 CLAS331", r"rome\b|roman\b|romans\b"),
    ("the holocaust", "HIST307 JWST345", r"holocaust|nazi"),
    ("immigration to the united states", "AAST322 ANTH264 AMST324", r"immigra|migra|diaspora"),
    ("terrorism and national security", "BSST200 BSST331 FGSM330", r"terroris|security"),
    ("poverty and inequality in america", "SOCY241 AAAS320 ECON175 ECON375", r"poverty|inequalit"),
    ("crime and the justice system", "CCJS100 CCJS105 CCJS300", r"crim|justice|polic(?:e|ing)|prison"),
    ("how does the us government work", "GVPT170", r"government|politic|congress|constitution"),
    ("international relations", "GVPT200", r"international (?:relation|politic|secur|system)|foreign policy|diploma"),
    ("disability studies", "WGSS105 CHSE205 EDSP220 WGSS305", r"disab"),
    ("lgbtq history and culture", "LGBT200 LGBT265 ENGL265", r"lgbt|queer|gay|sexualit"),
    ("moral philosophy and ethics", "PHIL140", r"ethic|moral"),
    ("symbolic logic", "PHIL170", r"\blogic"),
    # ---- arts, media, language
    ("film studies", "CINE245 CINE280 AMST204", r"film|cinema|movie"),
    ("shakespeare", "ENGL403 ENGL404 ENGL120", r"shakespeare"),
    ("photography class", "ARTT353 ARTH357", r"photo"),
    ("graphic design", "ARTT355 ARTT356 ARTT454", r"graphic|typograph|visual design"),
    ("music theory for beginners", "MUSC140 MUSC150", r"music|harmony"),
    ("jazz", "MUSC436 DANC158 MUSC453 MUSC455", r"jazz"),
    ("acting for people who never acted", "THET120 THET110", r"acting|theat|actor|perform"),
    ("news writing and journalism", "JOUR201 JOUR320", r"journalis|news|report"),
    ("get better at public speaking", "COMM107 INAG110 LGBT350", r"speak|speech|oral comm|public address|presentation"),
    # ---- health and people
    ("abnormal psychology and mental illness", "PSYC353 PSYC330", r"psychopatholog|mental (?:illness|health|disorder)|abnormal|psychiatr"),
    ("how kids grow and develop", "EDHD411 FMSC332 EDSP420 EDHD431", r"child|infan|adolescen"),
    ("how the body responds to exercise", "KNES360 KNES300", r"exercis|movement|physical activ"),
    ("how diseases spread through a population", "EPIB301 EPIB330", r"epidemi|disease|infect|outbreak"),
    ("managing stress", "HLTH285", r"stress|well-?being|mindful|coping"),
    ("women's health", "HLTH471 WGSS471", r"women|matern|reproduct|gender"),
]

# (question, what every result must satisfy). Code can check these exactly from the course's own record.
FILTERS = [
    ("400-level history classes about war", {"dept": ["HIST"], "level": 4}),
    ("300-level psychology courses", {"dept": ["PSYC"], "level": 3}),
    ("easy 100-level science classes about space", {"dept": ["ASTR", "PHYS", "GEOL", "AOSC"], "level": 1}),
    ("english classes about poetry", {"dept": ["ENGL"]}),
    ("upper level economics courses on trade", {"dept": ["ECON"], "min_level": 3}),
    ("DVUP courses about race", {"gen_ed": "DVUP"}),
    ("a gen ed humanities class about art", {"gen_ed": "DSHU"}),
    ("DSNL lab science courses", {"gen_ed": "DSNL"}),
    ("scholarship in practice classes about media", {"gen_ed": "DSSP"}),
    ("computer science classes at the 400 level about graphics", {"dept": ["CMSC"], "level": 4}),
    ("1 credit classes about music", {"credits": 1}),
    ("graduate courses in statistics", {"min_level": 6}),
]

# Nothing at UMD covers these, so the best result is none at all: that's what the score cutoff is for.
NOTHING = [
    "how to fix a car engine", "knitting and crochet", "best pizza near campus", "how to play fortnite",
    "wedding planning", "learn to skydive",
]
