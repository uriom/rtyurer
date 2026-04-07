KUFAR_CATEGORIES = {
    "🚗 Авто": {
        "id": "10100"
    },
    "🏠 Гараж": {
        "id": "20800"
    },
    "🛍 Остальной Kufar": {
        "id": "general"
    },
}

DEFAULT_SEARCH_SOURCES = [
    {
        "url": "https://re.kufar.by/l/belarus/kupit/garazh",
        "category": "🏠 Гараж",
        "category_id": "20800",
        "sort_order": 10,
    },
    {
        "url": "https://auto.kufar.by/l/cars?elementType=auto_mp",
        "category": "🚗 Авто",
        "category_id": "10100",
        "sort_order": 20,
    },
    {
        "url": "https://www.kufar.by/l/telefony-i-planshety?elementType=popular_categories",
        "category": "🛍 Остальной Kufar",
        "category_id": "general",
        "sort_order": 30,
    },
    {
        "url": "https://www.kufar.by/l/kompyuternaya-tehnika?elementType=popular_categories",
        "category": "🛍 Остальной Kufar",
        "category_id": "general",
        "sort_order": 40,
    },
    {
        "url": "https://www.kufar.by/l/elektronika?elementType=popular_categories",
        "category": "🛍 Остальной Kufar",
        "category_id": "general",
        "sort_order": 50,
    },
]

KUFAR_REGIONS = {
    "Минск и область": {
        "key": "minsk",
        "cities": {
            "Минск": "minsk",
            "Борисов": "borisov",
            "Жодино": "zhodino",
            "Солигорск": "soligorsk",
            "Молодечно": "molodechno",
            "Дзержинск": "dzerzhinsk",
            "Вилейка": "vilejka",
            "Воложин": "volozhin",
            "Заславль": "zaslavl",
            "Клецк": "kleck",
            "Копыль": "kopyl",
            "Логойск": "logojsk",
            "Любань": "lyuban",
            "Марьина Горка": "marina-gorka",
            "Несвиж": "nesvizh",
            "Слуцк": "sluck",
            "Смолевичи": "smolevichi",
            "Старые Дороги": "starye-dorogi",
            "Столбцы": "stolbcy",
            "Узда": "uzda",
            "Фаниполь": "fanipol",
        }
    },
    "Брестская область": {
        "key": "brest",
        "cities": {
            "Брест": "brest",
            "Барановичи": "baranovichi",
            "Пинск": "pinsk",
            "Кобрин": "kobrin",
            "Береза": "bereza",
            "Белоозерск": "beloozersk",
            "Высокое": "vysokoe",
            "Ганцевичи": "gancevichi",
            "Городище": "gorodishche",
            "Давид-Городок": "davyd-haradok",
            "Дрогичин": "drogichin",
            "Жабинка": "zhabinka",
            "Иваново": "ivanovo",
            "Ивацевичи": "ivacevichi",
            "Каменец": "kamenec",
            "Лунинец": "luninec",
            "Ляховичи": "lyahovichi",
            "Малорита": "malorita",
            "Микашевичи": "mikashevichy",
            "Пружаны": "pruzhany",
            "Ружаны": "ruzhany",
            "Столин": "stolin",
        }
    },
    "Гомельская область": {
        "key": "gomel",
        "cities": {
            "Гомель": "gomel",
            "Мозырь": "mozyr",
            "Речица": "rechica",
            "Светлогорск": "svetlogorsk",
            "Жлобин": "zhlobin",
            "Калинковичи": "kalinkovichi",
            "Рогачев": "rogachev",
            "Добруш": "dobrush",
            "Ельск": "elsk",
            "Корма": "korma",
            "Лельчицы": "lelchicy",
            "Наровля": "narovlya",
            "Петриков": "petrikov",
            "Хойники": "hojniki",
            "Большевик": "bolshevik",
            "Брагин": "bragin",
            "Буда-Кошелева": "buda-koshelevo",
            "Василевичи": "vasilevichy",
            "Ветка": "vetka",
            "Костюковка": "kostyukovka",
            "Лоев": "loev",
        }
    },
    "Гродненская область": {
        "key": "grodno",
        "cities": {
            "Гродно": "grodno",
            "Лида": "lida",
            "Волковыск": "volkovysk",
            "Слоним": "slonim",
            "Новогрудок": "novogrudok",
            "Сморгонь": "smorgon",
            "Мосты": "mosty",
            "Островец": "ostrovec",
            "Ошмяны": "oshmyany",
            "Щучин": "shchuchin",
            "Березовка": "berezovka",
            "Дятлово": "dyatlovo",
            "Зельва": "zelva",
            "Ивье": "ivie",
            "Кореличи": "korelichi",
            "Красносельский": "krasnoselskij",
            "Мир": "mir",
            "Радунь": "radun",
            "Свислочь": "svisloch",
            "Скидель": "skidel",
        }
    },
    "Могилевская область": {
        "key": "mogilev",
        "cities": {
            "Могилев": "mogilev",
            "Бобруйск": "bobrujsk",
            "Осиповичи": "osipovichi",
            "Кричев": "krichev",
            "Мстиславль": "mstislavl",
            "Белыничи": "belynichi",
            "Быхов": "byhov",
            "Горки": "gorki",
            "Климовичи": "klimovichi",
            "Кличев": "klichev",
            "Круглое": "krugloe",
            "Славгород": "slavgorod",
            "Чаусы": "chausy",
            "Чериков": "cherikov",
            "Шклов": "shklov",
            "Дрибин": "dribin",
            "Елизово": "elizovo",
            "Кировск": "kirovsk",
            "Костюковичи": "kostyukovichi",
        }
    },
    "Витебская область": {
        "key": "vitebsk",
        "cities": {
            "Витебск": "vitebsk",
            "Новополоцк": "novopolock",
            "Полоцк": "polock",
            "Орша": "orsha",
            "Глубокое": "glubokoe",
            "Лепель": "lepel",
            "Миоры": "miory",
            "Поставы": "postavy",
            "Городок": "gorodok",
            "Толочин": "tolochin",
            "Ушачи": "ushachi",
            "Чашники": "chashniki",
            "Бешенковичи": "beshenkovichi",
            "Барань": "baran",
            "Браслав": "braslav",
            "Верхнедвинск": "verhnedvinsk",
            "Ветрино": "vetrino",
            "Докшицы": "dokshicy",
            "Дубровно": "dubrovno",
            "Коханово": "kohanovo",
            "Лиозно": "liozno",
            "Новолукомль": "novolukoml",
        }
    },
    "Все регионы": {
        "key": "all",
        "cities": {}
    }
}

ADS_TTL_DAYS = 7
AD_AGE_LIMIT_DAYS = 6
PARSER_INTERVAL = 60
BATCH_SIZE = 20
