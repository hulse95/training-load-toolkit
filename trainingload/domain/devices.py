"""The name of the device an activity was recorded on, from the two numbers its FIT file gives (ADR 0043): the
manufacturer and the product. The serial number, which identifies one person's device, is never read.

Numbers from Garmin's FIT SDK profile (manufacturer, garmin_product; checked 2026-12-16). One not listed keeps its
number ("Garmin product 1234"), so adding it here names the activities already stored at the next tl data rebuild."""

GARMIN = 1
MANUFACTURERS = {GARMIN: 'Garmin', 23: 'Suunto', 32: 'Wahoo', 70: 'Sigma', 89: 'Tacx', 123: 'Polar', 260: 'Zwift',
                 265: 'Strava', 267: 'Bryton', 281: 'TrainerRoad', 282: 'The Sufferfest', 289: 'Hammerhead',
                 294: 'Coros', 305: 'WHOOP', 340: 'Peloton'}
# model: its product numbers (one per region)
GARMIN_MODELS = {
    'Bike Speed Sensor': (9, 15, 3192), 'Edge 1000': (1836, 2052, 2053, 2070, 2100, 2274),
    'Edge 1030': (2713, 2924, 3095), 'Edge 1030 Plus': (3570, 3812), 'Edge 1040': (3843, 4305), 'Edge 1050': (4440,),
    'Edge 1060': (4962,), 'Edge 130': (2909, 3092), 'Edge 130 Plus': (3558, 3813), 'Edge 20': (2238, 2290),
    'Edge 200': (1325, 1555), 'Edge 25': (2147, 2288, 2289), 'Edge 500': (1036, 1199, 1213, 1387, 1422),
    'Edge 510': (1561, 1742, 1821, 1918), 'Edge 520': (2067, 2260, 2261), 'Edge 520 Plus': (3112, 3142),
    'Edge 530': (3121, 3349), 'Edge 540': (4061,), 'Edge 550': (4633,), 'Edge 800': (1169, 1333, 1334, 1386, 1497),
    'Edge 810': (1567, 1721, 1822, 1823), 'Edge 820': (2530, 2599, 2600, 2628, 2629, 2630), 'Edge 830': (3122, 3350),
    'Edge 840': (4062,), 'Edge 850': (4634,), 'Edge Explore': (3011,), 'Edge Explore 1000': (2204,),
    'Edge Explore 820': (2531,), 'Edge MTB': (4655,), 'Edge Touring': (1736,), 'Edge Explore 2': (4169,),
    'Edge Explore 3': (4970,), 'Edge Explore 3 Plus': (4972,), 'Epix': (1988, 2332, 2457), 'Epix (Gen 2)': (3943, 3944),
    'Epix (Gen 2) Pro 42': (4312,), 'Epix (Gen 2) Pro 47': (4313,), 'Epix (Gen 2) Pro 51': (4314,), 'Fenix': (1551,),
    'Fenix 2': (1967,), 'Fenix 3': (2050, 2188, 2189, 2293, 2407, 2408), 'Fenix 3 Chronos': (2432, 2675),
    'Fenix 3 HR': (2413, 2473, 2474, 2475, 2476, 2477), 'Fenix 5': (2697, 2796), 'Fenix 5 Plus': (3110,),
    'Fenix 5S': (2544, 2797), 'Fenix 5S Plus': (2900, 3134), 'Fenix 5X': (2604, 2798), 'Fenix 5X Plus': (3111, 3135),
    'Fenix 6': (3290, 3515), 'Fenix 6 Sport': (3289, 3514), 'Fenix 6S': (3288, 3513), 'Fenix 6S Sport': (3287, 3512),
    'Fenix 6X': (3291, 3516), 'Fenix 7': (3906, 3909), 'Fenix 7 Pro Solar': (4375, 4595), 'Fenix 7S': (3905, 3908),
    'Fenix 7S Pro Solar': (4374,), 'Fenix 7X': (3907, 3910), 'Fenix 7X Pro Solar': (4376,), 'Fenix 8': (4536,),
    'Fenix 8 Pro': (4631,), 'Fenix 8 Small': (4534,), 'Fenix 8 Solar': (4532,), 'Fenix 8 Solar Large': (4533,),
    'Fenix 9': (5134,), 'Fenix 9 43mm': (5133,), 'Fenix 9 Pro 43mm': (4952,), 'Fenix 9 Pro 47mm': (4953,),
    'Fenix 9 Pro 51mm': (4954,), 'Fenix 9 Pro Solar 47mm': (4955,), 'Fenix 9 Pro Solar 51mm': (4956,),
    'Fenix E': (4666,), 'Forerunner 10': (1482, 1688), 'Forerunner 110': (1124, 1274), 'Forerunner 15': (1903, 2061),
    'Forerunner 165': (4432,), 'Forerunner 165 Music': (4433,), 'Forerunner 170': (4815,),
    'Forerunner 170 Music': (4814,), 'Forerunner 210': (1360,), 'Forerunner 220': (1632, 1930, 1931, 2073, 2174),
    'Forerunner 225': (14, 2153, 2219), 'Forerunner 230': (2157, 2313),
    'Forerunner 235': (2396, 2397, 2431, 2733, 3144), 'Forerunner 245': (3076, 3145),
    'Forerunner 245 Music': (3077, 3321), 'Forerunner 25': (2148,), 'Forerunner 255': (3992,),
    'Forerunner 255 Music': (3990,), 'Forerunner 255 Small': (3993,), 'Forerunner 255 Small Music': (3991,),
    'Forerunner 265 Large': (4257,), 'Forerunner 265 Small': (4258,), 'Forerunner 30': (2891, 2977),
    'Forerunner 301': (473, 474, 475, 494), 'Forerunner 310XT': (1018,), 'Forerunner 310XT 4T': (1446,),
    'Forerunner 35': (2503, 2667, 2668, 2727, 2814), 'Forerunner 35 Hebrew': (2650,), 'Forerunner 405': (717, 987),
    'Forerunner 45': (3282, 3469), 'Forerunner 50': (782,), 'Forerunner 55': (3869, 4033),
    'Forerunner 570 Large': (4570,), 'Forerunner 570 Small': (4574,), 'Forerunner 60': (988,),
    'Forerunner 610': (1345, 1410), 'Forerunner 620': (1623, 1928, 1929, 2072, 2173),
    'Forerunner 630': (2156, 2310, 2311), 'Forerunner 645': (2886, 3003), 'Forerunner 645 Music': (2888, 3004),
    'Forerunner 70': (1436,), 'Forerunner 70 (2026)': (4916,), 'Forerunner 735XT': (2158, 2533, 2534),
    'Forerunner 745': (3589, 3794), 'Forerunner 910XT': (1328, 1537, 1600, 1664),
    'Forerunner 920XT': (1765, 2130, 2131, 2132), 'Forerunner 935': (2691, 2833), 'Forerunner 945': (3113, 3441),
    'Forerunner 945 LTE': (3652, 3978), 'Forerunner 955': (4024,), 'Forerunner 965': (4315,),
    'Forerunner 970': (4565,), 'Instinct 2': (3888, 4071), 'Instinct 2S': (3889,), 'Instinct 2X': (4394,),
    'Instinct 3 AMOLED 45mm': (4586,), 'Instinct 3 AMOLED 50mm': (4587,), 'Instinct 3 Solar 45mm': (4585,),
    'Instinct 3 Solar 50mm': (4759,), 'Instinct Crossover': (4155,), 'Instinct Crossover AMOLED': (4678,),
    'Instinct E 40mm': (4583,), 'Instinct E 45mm': (4584,), 'Instinct Esports': (3126,), 'Instinct Solar': (3466,),
    'Venu': (3226, 3737, 3740), 'Venu 2': (3703, 3950), 'Venu 2 Plus': (3851, 4017), 'Venu 2S': (3704, 3949),
    'Venu 3': (4260,), 'Venu 3S': (4261,), 'Venu 4': (4643,), 'Venu 4S': (4644,), 'Venu Sq': (3600, 3837),
    'Venu Sq 2': (4115,), 'Venu Sq 2 Music': (4116,), 'Venu Sq Music': (3596,), 'Venu Sq Music v2': (3599,),
    'Venu X1': (4603,), 'Vivoactive': (1907, 2160), 'Vivoactive HR': (2337, 2497),
    'Vivoactive 3': (2700, 3473), 'Vivoactive 3 Music LTE': (3066,), 'Vivoactive 3 Music': (2988,),
    'Vivoactive 4 Large': (3225,), 'Vivoactive 4 Small': (3224,), 'Vivoactive 5': (4426,), 'Vivoactive 6': (4625,),
}
# makers of power meters and trainers, for the sensor that sent the power (ADR 0056); 29 is Saxonar, who make power2max
METER_MAKERS = {**MANUFACTURERS, 6: 'SRM', 7: 'Quarq', 9: 'Saris', 29: 'power2max', 41: 'Shimano', 48: 'Pioneer', 51: '4iiii',
                60: 'Rotor', 63: 'Specialized', 69: 'Stages', 73: 'Wattbike', 86: 'Elite', 263: 'Favero'}
GARMIN_PRODUCTS = {n: name for name, numbers in GARMIN_MODELS.items() for n in numbers}
GARMIN_PRODUCTS[65534] = 'Garmin Connect'   # made or edited on the website, e.g. activities merged there


def name(manufacturer, product=None):
    """'Edge 530', 'Zwift', 'Garmin product 1234', or None when the file doesn't say (or the maker isn't listed)."""
    maker = MANUFACTURERS.get(manufacturer)
    if manufacturer != GARMIN or product is None:
        return maker
    return GARMIN_PRODUCTS.get(product) or f'{maker} product {product}'


BLUETOOTH_METER, ANT_METER = 'Bluetooth power meter', 'ANT+ power meter'   # a meter whose make the file doesn't give


def meter(sensor):
    """The power sensor of a file (platform.fit.power_sensor) as text: 'Stages', 'Power meter (make 999)', or
    'Bluetooth power meter' when the file doesn't give its make, as most don't over Bluetooth. None without one."""
    if not sensor:
        return None
    maker = sensor.get('manufacturer')
    if maker is None:
        return BLUETOOTH_METER if sensor.get('link') == 'ble' else ANT_METER
    return (name(maker, sensor.get('product')) if maker == GARMIN else METER_MAKERS.get(maker)) or f'Power meter (make {maker})'
