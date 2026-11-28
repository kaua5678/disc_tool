/* 自动生成（analytics/gen_agent_names.mjs）——别手改。
 * 英文名 ↔ 角色 id ↕ 内部代号 ↕ 中文名；外加邦布表
 * 来源：站点 data/agents_registry.json + data.json + index.html 的 AGENT_CN + bangboos.json
 * 共 65 个角色 / 44 个邦布
 */
(function (g) {
  var T = {
    byEn: {
      "Anby": {
        "id": 1011,
        "en": "Anby",
        "code": "anbi",
        "cn": "安比",
        "element": "Electric",
        "role": "Stun"
      },
      "Nekomata": {
        "id": 1021,
        "en": "Nekomata",
        "code": "tsubaki",
        "cn": "猫又",
        "element": "Physical",
        "role": "Attack"
      },
      "Nicole": {
        "id": 1031,
        "en": "Nicole",
        "code": "nicole",
        "cn": "妮可",
        "element": "Ether",
        "role": "Support"
      },
      "Soldier 11": {
        "id": 1041,
        "en": "Soldier 11",
        "code": "longinus",
        "cn": "「11号」",
        "element": "Fire",
        "role": "Attack"
      },
      "Yidhari": {
        "id": 1051,
        "en": "Yidhari",
        "code": "yidhari",
        "cn": "伊德海莉",
        "element": "Ice",
        "role": "Rupture"
      },
      "Corin": {
        "id": 1061,
        "en": "Corin",
        "code": "corin",
        "cn": "可琳",
        "element": "Physical",
        "role": "Attack"
      },
      "Caesar": {
        "id": 1071,
        "en": "Caesar",
        "code": "caesar",
        "cn": "凯撒",
        "element": "Physical",
        "role": "Defense"
      },
      "Billy": {
        "id": 1081,
        "en": "Billy",
        "code": "billy",
        "cn": "比利",
        "element": "Physical",
        "role": "Attack"
      },
      "Miyabi": {
        "id": 1091,
        "en": "Miyabi",
        "code": "unagi",
        "cn": "雅",
        "element": "Frostbite",
        "role": "Anomaly"
      },
      "Koleda": {
        "id": 1101,
        "en": "Koleda",
        "code": "koleda",
        "cn": "珂蕾妲",
        "element": "Fire",
        "role": "Stun"
      },
      "Anton": {
        "id": 1111,
        "en": "Anton",
        "code": "anton",
        "cn": "安东",
        "element": "Electric",
        "role": "Attack"
      },
      "Ben": {
        "id": 1121,
        "en": "Ben",
        "code": "ben",
        "cn": "本",
        "element": "Fire",
        "role": "Defense"
      },
      "Soukaku": {
        "id": 1131,
        "en": "Soukaku",
        "code": "aokaku",
        "cn": "苍角",
        "element": "Ice",
        "role": "Support"
      },
      "Lycaon": {
        "id": 1141,
        "en": "Lycaon",
        "code": "lycaon",
        "cn": "莱卡恩",
        "element": "Ice",
        "role": "Stun"
      },
      "Lucy": {
        "id": 1151,
        "en": "Lucy",
        "code": "lucy",
        "cn": "露西",
        "element": "Fire",
        "role": "Support"
      },
      "Lighter": {
        "id": 1161,
        "en": "Lighter",
        "code": "lighter",
        "cn": "莱特",
        "element": "Fire",
        "role": "Stun"
      },
      "Burnice": {
        "id": 1171,
        "en": "Burnice",
        "code": "burnice",
        "cn": "柏妮思",
        "element": "Fire",
        "role": "Anomaly"
      },
      "Grace": {
        "id": 1181,
        "en": "Grace",
        "code": "lisa",
        "cn": "格莉丝",
        "element": "Electric",
        "role": "Anomaly"
      },
      "Ellen": {
        "id": 1191,
        "en": "Ellen",
        "code": "ellen",
        "cn": "艾莲",
        "element": "Ice",
        "role": "Attack"
      },
      "Harumasa": {
        "id": 1201,
        "en": "Harumasa",
        "code": "harumasa",
        "cn": "悠真",
        "element": "Electric",
        "role": "Attack"
      },
      "Rina": {
        "id": 1211,
        "en": "Rina",
        "code": "rina",
        "cn": "丽娜",
        "element": "Electric",
        "role": "Support"
      },
      "Yanagi": {
        "id": 1221,
        "en": "Yanagi",
        "code": "yanagi",
        "cn": "柳",
        "element": "Electric",
        "role": "Anomaly"
      },
      "Zhu Yuan": {
        "id": 1241,
        "en": "Zhu Yuan",
        "code": "ZhuYuan",
        "cn": "朱鸢",
        "element": "Ether",
        "role": "Attack"
      },
      "Qingyi": {
        "id": 1251,
        "en": "Qingyi",
        "code": "qingyi",
        "cn": "青衣",
        "element": "Electric",
        "role": "Stun"
      },
      "Jane": {
        "id": 1261,
        "en": "Jane",
        "code": "janedoe",
        "cn": "简",
        "element": "Physical",
        "role": "Anomaly"
      },
      "Seth": {
        "id": 1271,
        "en": "Seth",
        "code": "seth",
        "cn": "赛斯",
        "element": "Electric",
        "role": "Defense"
      },
      "Piper": {
        "id": 1281,
        "en": "Piper",
        "code": "clara",
        "cn": "派派",
        "element": "Physical",
        "role": "Anomaly"
      },
      "Hugo Vlad": {
        "id": 1291,
        "en": "Hugo Vlad",
        "code": "hugovlad",
        "cn": "雨果",
        "element": "Ice",
        "role": "Attack"
      },
      "Orphie & Magus": {
        "id": 1301,
        "en": "Orphie & Magus",
        "code": "brujas",
        "cn": "奥菲丝&「鬼火」",
        "element": "Fire",
        "role": "Attack"
      },
      "Astra Yao": {
        "id": 1311,
        "en": "Astra Yao",
        "code": "astra",
        "cn": "耀嘉音",
        "element": "Ether",
        "role": "Support"
      },
      "Evelyn": {
        "id": 1321,
        "en": "Evelyn",
        "code": "evelyn",
        "cn": "伊芙琳",
        "element": "Fire",
        "role": "Attack"
      },
      "Vivian": {
        "id": 1331,
        "en": "Vivian",
        "code": "vivian",
        "cn": "薇薇安",
        "element": "Ether",
        "role": "Anomaly"
      },
      "Zhao": {
        "id": 1341,
        "en": "Zhao",
        "code": "xiaozhao",
        "cn": "照",
        "element": "Ice",
        "role": "Defense"
      },
      "Pulchra": {
        "id": 1351,
        "en": "Pulchra",
        "code": "pulchra",
        "cn": "波可娜",
        "element": "Physical",
        "role": "Stun"
      },
      "Trigger": {
        "id": 1361,
        "en": "Trigger",
        "code": "trigger",
        "cn": "「扳机」",
        "element": "Electric",
        "role": "Stun"
      },
      "Yi Xuan": {
        "id": 1371,
        "en": "Yi Xuan",
        "code": "yixuan",
        "cn": "仪玄",
        "element": "Auric Inc",
        "role": "Rupture"
      },
      "SS - Anby": {
        "id": 1381,
        "en": "SS - Anby",
        "code": "silveranby",
        "cn": "零号·安比",
        "element": "Electric",
        "role": "Attack"
      },
      "Ju Fufu": {
        "id": 1391,
        "en": "Ju Fufu",
        "code": "jufufu",
        "cn": "橘福福",
        "element": "Fire",
        "role": "Stun"
      },
      "Alice": {
        "id": 1401,
        "en": "Alice",
        "code": "alice",
        "cn": "爱丽丝",
        "element": "Physical",
        "role": "Anomaly"
      },
      "Yuzuha": {
        "id": 1411,
        "en": "Yuzuha",
        "code": "yuzuha",
        "cn": "柚叶",
        "element": "Physical",
        "role": "Support"
      },
      "Pan Yinhu": {
        "id": 1421,
        "en": "Pan Yinhu",
        "code": "panyinhu",
        "cn": "潘引壶",
        "element": "Physical",
        "role": "Defense"
      },
      "Ye Shunguang": {
        "id": 1431,
        "en": "Ye Shunguang",
        "code": "zhenzhen",
        "cn": "叶瞬光",
        "element": "Honed Edge",
        "role": "Attack"
      },
      "Komano Manato": {
        "id": 1441,
        "en": "Komano Manato",
        "code": "norano",
        "cn": "真斗",
        "element": "Fire",
        "role": "Rupture"
      },
      "Lucia": {
        "id": 1451,
        "en": "Lucia",
        "code": "lucia",
        "cn": "卢西娅",
        "element": "Ether",
        "role": "Support"
      },
      "Seed": {
        "id": 1461,
        "en": "Seed",
        "code": "seed",
        "cn": "「席德」",
        "element": "Electric",
        "role": "Attack"
      },
      "Banyue": {
        "id": 1471,
        "en": "Banyue",
        "code": "banyue",
        "cn": "般岳",
        "element": "Fire",
        "role": "Rupture"
      },
      "Dialyn": {
        "id": 1481,
        "en": "Dialyn",
        "code": "azural",
        "cn": "琉音",
        "element": "Physical",
        "role": "Stun"
      },
      "Sunna": {
        "id": 1491,
        "en": "Sunna",
        "code": "summer",
        "cn": "千夏",
        "element": "Physical",
        "role": "Support"
      },
      "Aria": {
        "id": 1501,
        "en": "Aria",
        "code": "aria",
        "cn": "爱芮",
        "element": "Ether",
        "role": "Anomaly"
      },
      "Nangong Yu": {
        "id": 1511,
        "en": "Nangong Yu",
        "code": "nangongyu",
        "cn": "南宫羽",
        "element": "Ether",
        "role": "Stun"
      },
      "Cissia": {
        "id": 1521,
        "en": "Cissia",
        "code": "cissia",
        "cn": "希希芙",
        "element": "Electric",
        "role": "Attack"
      },
      "Billy SP": {
        "id": 1531,
        "en": "Billy SP",
        "code": "spbilly",
        "cn": "星徽·比利",
        "element": "Physical",
        "role": "Rupture"
      },
      "Promeia": {
        "id": 1541,
        "en": "Promeia",
        "code": "promeia",
        "cn": "普罗米娅",
        "element": "Ice",
        "role": "Anomaly"
      },
      "Pyrois": {
        "id": 1551,
        "en": "Pyrois",
        "code": "pyrois",
        "cn": "佩洛伊斯",
        "element": "Ether",
        "role": "Attack"
      },
      "Velina": {
        "id": 1561,
        "en": "Velina",
        "code": "velina",
        "cn": "维琳娜",
        "element": "Wind",
        "role": "Anomaly"
      },
      "Norma": {
        "id": 1571,
        "en": "Norma",
        "code": "norma",
        "cn": "诺姆",
        "element": "Fire",
        "role": "Stun"
      },
      "Remielle": {
        "id": 1581,
        "en": "Remielle",
        "code": "remielle",
        "cn": "蕾米埃尔",
        "element": "Lumiflux",
        "role": "Anomaly"
      },
      "Sigrid": {
        "id": 1591,
        "en": "Sigrid",
        "code": "sigrid",
        "cn": "希格莉德",
        "element": "Ice",
        "role": "Attack"
      },
      "Claret": {
        "id": 1611,
        "en": "Claret",
        "code": "claret",
        "cn": "克拉蕾",
        "element": "Electric",
        "role": "Armorer"
      },
      "Roxy": {
        "id": 1621,
        "en": "Roxy",
        "code": "pryce",
        "cn": "洛克茜",
        "element": "Wind",
        "role": "Stun"
      },
      "Severian": {
        "id": 1631,
        "en": "Severian",
        "code": "severian",
        "cn": "赛维里安",
        "element": "Wind",
        "role": "Attack"
      },
      "Phoenix": {
        "id": 1641,
        "en": "Phoenix",
        "code": "pheony",
        "cn": "菲欧妮",
        "element": "Fire",
        "role": "Anomaly"
      },
      "Sunbringer": {
        "id": 1601,
        "en": "Sunbringer",
        "code": "sunbringer",
        "cn": "挽昼",
        "element": "Genesis Flare",
        "role": "Armorer"
      },
      "Robin": {
        "id": 1661,
        "en": "Robin",
        "code": "robin",
        "cn": "知更鸟",
        "element": "Ether",
        "role": "Defense"
      },
      "Kafka": {
        "id": 1651,
        "en": "Kafka",
        "code": "kafka",
        "cn": "卡芙卡",
        "element": "Electric",
        "role": "Anomaly"
      }
    },
    byId: {
      "1011": {
        "id": 1011,
        "en": "Anby",
        "code": "anbi",
        "cn": "安比",
        "element": "Electric",
        "role": "Stun"
      },
      "1021": {
        "id": 1021,
        "en": "Nekomata",
        "code": "tsubaki",
        "cn": "猫又",
        "element": "Physical",
        "role": "Attack"
      },
      "1031": {
        "id": 1031,
        "en": "Nicole",
        "code": "nicole",
        "cn": "妮可",
        "element": "Ether",
        "role": "Support"
      },
      "1041": {
        "id": 1041,
        "en": "Soldier 11",
        "code": "longinus",
        "cn": "「11号」",
        "element": "Fire",
        "role": "Attack"
      },
      "1051": {
        "id": 1051,
        "en": "Yidhari",
        "code": "yidhari",
        "cn": "伊德海莉",
        "element": "Ice",
        "role": "Rupture"
      },
      "1061": {
        "id": 1061,
        "en": "Corin",
        "code": "corin",
        "cn": "可琳",
        "element": "Physical",
        "role": "Attack"
      },
      "1071": {
        "id": 1071,
        "en": "Caesar",
        "code": "caesar",
        "cn": "凯撒",
        "element": "Physical",
        "role": "Defense"
      },
      "1081": {
        "id": 1081,
        "en": "Billy",
        "code": "billy",
        "cn": "比利",
        "element": "Physical",
        "role": "Attack"
      },
      "1091": {
        "id": 1091,
        "en": "Miyabi",
        "code": "unagi",
        "cn": "雅",
        "element": "Frostbite",
        "role": "Anomaly"
      },
      "1101": {
        "id": 1101,
        "en": "Koleda",
        "code": "koleda",
        "cn": "珂蕾妲",
        "element": "Fire",
        "role": "Stun"
      },
      "1111": {
        "id": 1111,
        "en": "Anton",
        "code": "anton",
        "cn": "安东",
        "element": "Electric",
        "role": "Attack"
      },
      "1121": {
        "id": 1121,
        "en": "Ben",
        "code": "ben",
        "cn": "本",
        "element": "Fire",
        "role": "Defense"
      },
      "1131": {
        "id": 1131,
        "en": "Soukaku",
        "code": "aokaku",
        "cn": "苍角",
        "element": "Ice",
        "role": "Support"
      },
      "1141": {
        "id": 1141,
        "en": "Lycaon",
        "code": "lycaon",
        "cn": "莱卡恩",
        "element": "Ice",
        "role": "Stun"
      },
      "1151": {
        "id": 1151,
        "en": "Lucy",
        "code": "lucy",
        "cn": "露西",
        "element": "Fire",
        "role": "Support"
      },
      "1161": {
        "id": 1161,
        "en": "Lighter",
        "code": "lighter",
        "cn": "莱特",
        "element": "Fire",
        "role": "Stun"
      },
      "1171": {
        "id": 1171,
        "en": "Burnice",
        "code": "burnice",
        "cn": "柏妮思",
        "element": "Fire",
        "role": "Anomaly"
      },
      "1181": {
        "id": 1181,
        "en": "Grace",
        "code": "lisa",
        "cn": "格莉丝",
        "element": "Electric",
        "role": "Anomaly"
      },
      "1191": {
        "id": 1191,
        "en": "Ellen",
        "code": "ellen",
        "cn": "艾莲",
        "element": "Ice",
        "role": "Attack"
      },
      "1201": {
        "id": 1201,
        "en": "Harumasa",
        "code": "harumasa",
        "cn": "悠真",
        "element": "Electric",
        "role": "Attack"
      },
      "1211": {
        "id": 1211,
        "en": "Rina",
        "code": "rina",
        "cn": "丽娜",
        "element": "Electric",
        "role": "Support"
      },
      "1221": {
        "id": 1221,
        "en": "Yanagi",
        "code": "yanagi",
        "cn": "柳",
        "element": "Electric",
        "role": "Anomaly"
      },
      "1241": {
        "id": 1241,
        "en": "Zhu Yuan",
        "code": "ZhuYuan",
        "cn": "朱鸢",
        "element": "Ether",
        "role": "Attack"
      },
      "1251": {
        "id": 1251,
        "en": "Qingyi",
        "code": "qingyi",
        "cn": "青衣",
        "element": "Electric",
        "role": "Stun"
      },
      "1261": {
        "id": 1261,
        "en": "Jane",
        "code": "janedoe",
        "cn": "简",
        "element": "Physical",
        "role": "Anomaly"
      },
      "1271": {
        "id": 1271,
        "en": "Seth",
        "code": "seth",
        "cn": "赛斯",
        "element": "Electric",
        "role": "Defense"
      },
      "1281": {
        "id": 1281,
        "en": "Piper",
        "code": "clara",
        "cn": "派派",
        "element": "Physical",
        "role": "Anomaly"
      },
      "1291": {
        "id": 1291,
        "en": "Hugo Vlad",
        "code": "hugovlad",
        "cn": "雨果",
        "element": "Ice",
        "role": "Attack"
      },
      "1301": {
        "id": 1301,
        "en": "Orphie & Magus",
        "code": "brujas",
        "cn": "奥菲丝&「鬼火」",
        "element": "Fire",
        "role": "Attack"
      },
      "1311": {
        "id": 1311,
        "en": "Astra Yao",
        "code": "astra",
        "cn": "耀嘉音",
        "element": "Ether",
        "role": "Support"
      },
      "1321": {
        "id": 1321,
        "en": "Evelyn",
        "code": "evelyn",
        "cn": "伊芙琳",
        "element": "Fire",
        "role": "Attack"
      },
      "1331": {
        "id": 1331,
        "en": "Vivian",
        "code": "vivian",
        "cn": "薇薇安",
        "element": "Ether",
        "role": "Anomaly"
      },
      "1341": {
        "id": 1341,
        "en": "Zhao",
        "code": "xiaozhao",
        "cn": "照",
        "element": "Ice",
        "role": "Defense"
      },
      "1351": {
        "id": 1351,
        "en": "Pulchra",
        "code": "pulchra",
        "cn": "波可娜",
        "element": "Physical",
        "role": "Stun"
      },
      "1361": {
        "id": 1361,
        "en": "Trigger",
        "code": "trigger",
        "cn": "「扳机」",
        "element": "Electric",
        "role": "Stun"
      },
      "1371": {
        "id": 1371,
        "en": "Yi Xuan",
        "code": "yixuan",
        "cn": "仪玄",
        "element": "Auric Inc",
        "role": "Rupture"
      },
      "1381": {
        "id": 1381,
        "en": "SS - Anby",
        "code": "silveranby",
        "cn": "零号·安比",
        "element": "Electric",
        "role": "Attack"
      },
      "1391": {
        "id": 1391,
        "en": "Ju Fufu",
        "code": "jufufu",
        "cn": "橘福福",
        "element": "Fire",
        "role": "Stun"
      },
      "1401": {
        "id": 1401,
        "en": "Alice",
        "code": "alice",
        "cn": "爱丽丝",
        "element": "Physical",
        "role": "Anomaly"
      },
      "1411": {
        "id": 1411,
        "en": "Yuzuha",
        "code": "yuzuha",
        "cn": "柚叶",
        "element": "Physical",
        "role": "Support"
      },
      "1421": {
        "id": 1421,
        "en": "Pan Yinhu",
        "code": "panyinhu",
        "cn": "潘引壶",
        "element": "Physical",
        "role": "Defense"
      },
      "1431": {
        "id": 1431,
        "en": "Ye Shunguang",
        "code": "zhenzhen",
        "cn": "叶瞬光",
        "element": "Honed Edge",
        "role": "Attack"
      },
      "1441": {
        "id": 1441,
        "en": "Komano Manato",
        "code": "norano",
        "cn": "真斗",
        "element": "Fire",
        "role": "Rupture"
      },
      "1451": {
        "id": 1451,
        "en": "Lucia",
        "code": "lucia",
        "cn": "卢西娅",
        "element": "Ether",
        "role": "Support"
      },
      "1461": {
        "id": 1461,
        "en": "Seed",
        "code": "seed",
        "cn": "「席德」",
        "element": "Electric",
        "role": "Attack"
      },
      "1471": {
        "id": 1471,
        "en": "Banyue",
        "code": "banyue",
        "cn": "般岳",
        "element": "Fire",
        "role": "Rupture"
      },
      "1481": {
        "id": 1481,
        "en": "Dialyn",
        "code": "azural",
        "cn": "琉音",
        "element": "Physical",
        "role": "Stun"
      },
      "1491": {
        "id": 1491,
        "en": "Sunna",
        "code": "summer",
        "cn": "千夏",
        "element": "Physical",
        "role": "Support"
      },
      "1501": {
        "id": 1501,
        "en": "Aria",
        "code": "aria",
        "cn": "爱芮",
        "element": "Ether",
        "role": "Anomaly"
      },
      "1511": {
        "id": 1511,
        "en": "Nangong Yu",
        "code": "nangongyu",
        "cn": "南宫羽",
        "element": "Ether",
        "role": "Stun"
      },
      "1521": {
        "id": 1521,
        "en": "Cissia",
        "code": "cissia",
        "cn": "希希芙",
        "element": "Electric",
        "role": "Attack"
      },
      "1531": {
        "id": 1531,
        "en": "Billy SP",
        "code": "spbilly",
        "cn": "星徽·比利",
        "element": "Physical",
        "role": "Rupture"
      },
      "1541": {
        "id": 1541,
        "en": "Promeia",
        "code": "promeia",
        "cn": "普罗米娅",
        "element": "Ice",
        "role": "Anomaly"
      },
      "1551": {
        "id": 1551,
        "en": "Pyrois",
        "code": "pyrois",
        "cn": "佩洛伊斯",
        "element": "Ether",
        "role": "Attack"
      },
      "1561": {
        "id": 1561,
        "en": "Velina",
        "code": "velina",
        "cn": "维琳娜",
        "element": "Wind",
        "role": "Anomaly"
      },
      "1571": {
        "id": 1571,
        "en": "Norma",
        "code": "norma",
        "cn": "诺姆",
        "element": "Fire",
        "role": "Stun"
      },
      "1581": {
        "id": 1581,
        "en": "Remielle",
        "code": "remielle",
        "cn": "蕾米埃尔",
        "element": "Lumiflux",
        "role": "Anomaly"
      },
      "1591": {
        "id": 1591,
        "en": "Sigrid",
        "code": "sigrid",
        "cn": "希格莉德",
        "element": "Ice",
        "role": "Attack"
      },
      "1601": {
        "id": 1601,
        "en": "Sunbringer",
        "code": "sunbringer",
        "cn": "挽昼",
        "element": "Genesis Flare",
        "role": "Armorer"
      },
      "1611": {
        "id": 1611,
        "en": "Claret",
        "code": "claret",
        "cn": "克拉蕾",
        "element": "Electric",
        "role": "Armorer"
      },
      "1621": {
        "id": 1621,
        "en": "Roxy",
        "code": "pryce",
        "cn": "洛克茜",
        "element": "Wind",
        "role": "Stun"
      },
      "1631": {
        "id": 1631,
        "en": "Severian",
        "code": "severian",
        "cn": "赛维里安",
        "element": "Wind",
        "role": "Attack"
      },
      "1641": {
        "id": 1641,
        "en": "Phoenix",
        "code": "pheony",
        "cn": "菲欧妮",
        "element": "Fire",
        "role": "Anomaly"
      },
      "1651": {
        "id": 1651,
        "en": "Kafka",
        "code": "kafka",
        "cn": "卡芙卡",
        "element": "Electric",
        "role": "Anomaly"
      },
      "1661": {
        "id": 1661,
        "en": "Robin",
        "code": "robin",
        "cn": "知更鸟",
        "element": "Ether",
        "role": "Defense"
      }
    },
    bangboos: {
      "53001": "Penguinboo",
      "53002": "Luckyboo",
      "53003": "Exploreboo",
      "53004": "Sumoboo",
      "53005": "Paperboo",
      "53006": "Bagboo",
      "53007": "Cryboo",
      "53008": "Avocaboo",
      "53009": "Boollseye",
      "53010": "Electroboo",
      "53011": "Magnetiboo",
      "53012": "Booressure",
      "53013": "Baddieboo",
      "53014": "Overtimeboo",
      "53015": "Brawlerboo",
      "53016": "Excaliboo",
      "53017": "Knightboo",
      "53019": "Bild N. Boolok",
      "53021": "Booltergeist",
      "54001": "Sharkboo",
      "54002": "Safety",
      "54003": "Devilboo",
      "54004": "Butler",
      "54005": "Amillion",
      "54006": "Rocketboo",
      "54008": "Plugboo",
      "54009": "Resonaboo",
      "54010": "Biggest Fan",
      "54011": "Red Moccus",
      "54012": "Officer Cui",
      "54013": "Bangvolver",
      "54014": "Agent Gulliver",
      "54015": "Snap",
      "54016": "Robin",
      "54017": "Belion",
      "54018": "Miss Esme",
      "54019": "Mercury",
      "54020": "Birkblick",
      "54021": "Sprout",
      "54022": "Ultra Jake",
      "54023": "Ariel",
      "54024": "Sleepwalkerboo",
      "54025": "Pom-Pom",
      "55098": "Eous"
    }
  };
  T.lookup = function (name) {
    if (!name) return null;
    var s = String(name).trim();
    if (T.byEn[s]) return T.byEn[s];
    var k = Object.keys(T.byEn).find(function (e) { return e.toLowerCase() === s.toLowerCase(); });
    return k ? T.byEn[k] : null;
  };
  T.lookupId = function (id) { return T.byId[String(id)] || null; };
  T.cnOf = function (name) {
    var r = T.lookup(name);
    if (r && r.cn) return r.cn;
    // 邦布没有中文名表，原样显示英文名（比编一个中文名靠谱）
    return String(name || "");
  };
  T.isBangboo = function (name) {
    var s = String(name || "").toLowerCase();
    return Object.keys(T.bangboos).some(function (k) { return String(T.bangboos[k]).toLowerCase() === s; });
  };
  if (typeof module !== "undefined" && module.exports) module.exports = T;
  if (g) g.ZZZAgentNames = T;
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this);
