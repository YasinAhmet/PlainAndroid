#!/usr/bin/env python3
"""Writes shared/maps/fishing.json: which fish live where, how to catch them and what the rules say (both map apps read it).

  build_fishing.py [LAKES.json…]   Overpass answers ("out body geom") holding the lakes' outlines, © OpenStreetMap contributors;
                                   without them the outlines already in fishing.json stay

What is caught where, the gear and the lakes' depths are general knowledge, not measurements. Sizes, limits and closed seasons are
from the amateur fishing communiqué 6/2 (no 2024/21, Resmî Gazete 11.08.2024/32629), tables 5, 6 and 7, as changed by no 2026/26
(16.09.2026/33372). The months below (ACTIVE) are a guess, corrected with what reached the fish markets (market.json, build_market.py).
fish_notes.txt: how each fish lives, why it takes its baits, and tips, our own words. What it eats and where it stays is from FishBase and
Wikipedia; the tips are anglers' general knowledge. A line: id|life tr|life en|why tr|why en|tips tr|tips en, the tips parted by " • "."""
from math import cos, hypot, radians
from pathlib import Path
import json
import sys

import fish_links

# id | Turkish | English | Latin | s(ea) or f(resh) | smallest size | most per day | closed season | best months | depth in metres
# closed seasons as day.month-day.month; "" = none in the communiqué; "X" = may not be caught at all; "cyp" = the carp family's, by province
FISH = """
lufer|Lüfer (çinekop, sarıkanat)|Bluefish|Pomatomus saltatrix|s|18 cm|5 kg||9-12|2-40
palamut|Palamut (torik)|Atlantic bonito|Sarda sarda|s|25 cm|5 kg|1.4-14.8|9-12|2-50
istavrit|İstavrit|Horse mackerel|Trachurus spp.|s|12 cm|5 kg||1-12|2-60
levrek|Levrek|European sea bass|Dicentrarchus labrax|s|25 cm|5 kg||10-4|0-15
cipura|Çipura|Gilt-head bream|Sparus aurata|s|20 cm|5 kg||9-12|1-30
karagoz|Karagöz|Two-banded bream|Diplodus vulgaris|s|18 cm|5 kg||9-5|1-40
sargoz|Sargoz|White bream|Diplodus sargus|s|21 cm|5 kg||10-4|0-25
mercan|Kırma mercan|Common pandora|Pagellus erythrinus|s|15 cm|5 kg||4-11|15-100
mirmir|Mırmır|Striped bream|Lithognathus mormyrus|s||5 kg||5-10|0-20
melanur|Melanur|Saddled bream|Oblada melanura|s||5 kg||5-11|0-15
barbunya|Barbunya|Red mullet|Mullus barbatus|s|12 cm|5 kg||4-10|10-100
tekir|Tekir|Striped red mullet|Mullus surmuletus|s|12 cm|5 kg||4-10|3-60
mezgit|Mezgit|Whiting|Merlangius merlangus|s|13 cm|5 kg||11-4|20-90
bakalyaro|Bakalyaro (berlam)|European hake|Merluccius merluccius|s|20 cm|5 kg||10-4|60-300
kefal|Kefal|Grey mullet|Mugil cephalus and relatives|s|20–35 cm|5 kg||4-11|0-10
zargana|Zargana|Garfish|Belone belone|s||5 kg||8-12|0-5
sardalya|Sardalya|Sardine|Sardina pilchardus|s||5 kg||6-11|2-50
hamsi|Hamsi|Anchovy|Engraulis encrasicolus|s||5 kg||11-2|2-60
kolyoz|Kolyoz|Atlantic chub mackerel|Scomber colias|s|18 cm|5 kg||6-11|5-60
uskumru|Uskumru|Atlantic mackerel|Scomber scombrus|s|20 cm|5 kg||11-4|5-80
kalkan|Kalkan|Turbot|Scophthalmus spp.|s|45 cm|1|15.4-15.6|2-4|15-80
dil|Dil balığı|Common sole|Solea solea|s|20 cm|5 kg|1.2-14.3|3-11|2-60
pisi|Pisi|Dab / flounder|Pleuronectiformes|s|20 cm|5 kg||10-4|2-50
kirlangic|Kırlangıç|Tub gurnard|Chelidonichthys lucerna|s|18 cm|5 kg||4-11|15-120
iskorpit|İskorpit|Black scorpionfish|Scorpaena porcus|s||5 kg||1-12|2-60
lipsoz|Lipsöz|Red scorpionfish|Scorpaena scrofa|s|15 cm|5 kg||4-11|20-150
eskina|Eşkina|Brown meagre|Sciaena umbra|s|35 cm|3||5-10|3-30
minekop|Minekop (kötek)|Shi drum|Umbrina cirrosa|s|45 cm|5 kg||5-10|1-30
izmarit|İzmarit|Picarel|Spicara spp.|s||5 kg||1-12|3-60
kupes|Kupes|Bogue|Boops boops|s||5 kg||4-12|2-60
sinarit|Sinagrit|Common dentex|Dentex dentex|s|35 cm|5 kg||5-11|15-80
akya|Akya (çıplak)|Leerfish|Lichia amia|s|40 cm|1|15.4-15.5|6-11|0-30
sarikuyruk|Sarıkuyruk (avcı)|Greater amberjack|Seriola dumerili|s|30 cm|1|15.4-15.5|6-11|15-100
lambuka|Lambuka|Mahi-mahi|Coryphaena hippurus|s|50 cm|1|1.1-14.8|8-11|0-20
yaziliorkinos|Yazılı orkinos|Little tunny|Euthynnus alletteratus|s|45 cm|2||7-11|0-60
lagos|Lagos (kaya levreği)|White grouper|Epinephelus aeneus|s|50 cm|1|1.6-31.8|5-10|10-80
orfoz|Orfoz|Dusky grouper|Epinephelus marginatus|s|||X||5-60
iskarmoz|İskarmoz (barakuda)|Barracuda|Sphyraena spp.|s||5 kg||6-11|0-30
kalamar|Kalamar|Squid|Loligo vulgaris|s||5 kg||10-3|3-50
supya|Sübye|Cuttlefish|Sepia officinalis|s||5 kg||11-5|1-40
ahtapot|Ahtapot|Octopus|Octopus vulgaris|s|750 g|1|15.4-31.10|11-3|1-50
sariagiz|Sarıağız|Meagre|Argyrosomus regius|s|25 cm|5 kg||5-10|3-50
trakonya|Trakonya|Greater weever|Trachinus draco|s||||5-10|1-50
balon|Balon balığı|Silver-cheeked pufferfish|Lagocephalus sceleratus|s||||1-12|1-60
aslan|Aslan balığı|Lionfish|Pterois miles|s||5 kg||1-12|2-60
sazan|Sazan|Common carp|Cyprinus carpio|f|40 cm|5|cyp|4-10|1-10
havuz|Havuz balığı (İsrail sazanı)|Prussian carp|Carassius gibelio|f||5 kg|cyp|4-10|0-6
turna|Turna|Northern pike|Esox lucius|f|40 cm|5|15.12-31.3|4-11|0-8
sudak|Sudak|Zander|Sander lucioperca|f|26 cm|10|15.3-30.4|5-11|3-20
tlevrek|Tatlısu levreği|European perch|Perca fluviatilis|f|18 cm|5 kg|15.3-30.4|5-11|1-12
yayin|Yayın|Wels catfish|Silurus glanis|f|90 cm|1|cyp|6-9|3-30
kadife|Kadife|Tench|Tinca tinca|f|26 cm|10|cyp|6-9|0-5
kizilkanat|Kızılkanat|Rudd|Scardinius erythrophthalmus|f||5 kg|cyp|5-10|0-4
tkefal|Tatlısu kefali|Chub|Squalius spp.|f|20 cm|5 kg|cyp|5-10|0-4
siraz|Siraz|Anatolian khramulya|Capoeta tinca|f|20 cm|5 kg|cyp|5-10|0-6
biyikli|Bıyıklı balık|Barbel|Barbus / Luciobarbus spp.|f||5 kg|cyp|5-10|0-6
gokkusagi|Gökkuşağı alabalığı|Rainbow trout|Oncorhynchus mykiss|f||10||10-5|0-15
alabalik|Doğal alabalık|Brown trout|Salmo spp.|f|25 cm|3|1.10-28.2|3-9|0-4
gumus|Gümüş balığı|Sand smelt|Atherina boyeri|f||5 kg|cyp|1-12|0-10
incikefali|İnci kefali|Pearl mullet|Alburnus tarichi|f|18 cm|5 kg|15.5-15.8|9-4|0-25
yilan|Yılan balığı|European eel|Anguilla anguilla|f|||X||0-10
"""

# how well it bites in each month, January … December, 0 (hardly found) … 9 (its best time); then other seas or lakes where that differs
# General knowledge about migration, spawning and water temperature: an estimate, not a count. Fixed waters by id, see WATER.
ACTIVE = """
lufer|432223467999|karadeniz:211123578985|bogaz:321223468998|izmit:432223467898|ege:765422234579|canakkale:654322345789
palamut|421101259985|karadeniz:210001389962|bogaz:310001259984|ege:753211124789|canakkale:532111237898
istavrit|776667788998|karadeniz:544567789987|bogaz:776667788999
levrek|887765445799|karadeniz:566766567887
cipura|654455667998
karagoz|766765556788
sargoz|887765444689
mercan|433567888764|akdeniz:554678888775|antalyak:554678888775
mirmir|322358999742|akdeniz:433468998864|antalyak:433468998864
melanur|322457888875
barbunya|433688778864
tekir|433678778864
mezgit|999863223689|karadeniz:899864334689
bakalyaro|888765556788
kefal|322467778875
zargana|332234579998|karadeniz:211234589975
sardalya|321235899964|marmara:211234799963
hamsi|985322223479|marmara:875433333457|bogaz:985322222368
kolyoz|211235799863
uskumru|577763222456
kalkan|378863334443
dil|224776667775
pisi|887643344789
kirlangic|434677777765
iskorpit|556777777766
lipsoz|334677788765
eskina|211357888742
minekop|211367898742
izmarit|778765667777
kupes|433567887765
sinarit|322468877975
akya|211357888863
sarikuyruk|322456788875
lambuka|100012358983
yaziliorkinos|322345788873
lagos|322467788875|akdeniz:433567888876|antalyak:433567888876
orfoz|211356778764
iskarmoz|322346788875|akdeniz:433456788876|antalyak:433456788876
kalamar|875432223589
supya|688985322345
ahtapot|787654444568
sariagiz|211468877642
trakonya|111357788642
balon|556677888876
aslan|667777888877
sazan|112478777632|ataturk:223588777643|seyhan:223588777643|karacaoren1:223588777643
havuz|112478888532
turna|335777556886
sudak|332357778885
tlevrek|333467778764
yayin|011247999731
kadife|001368998521
kizilkanat|112478887531
tkefal|222577777642
siraz|112467777532
biyikli|112467877632
gokkusagi|788887545788
alabalik|236898666642
gumus|666677777666
incikefali|775543235897
yilan|111357888752
"""
# fish that stay near the bottom: where it is much deeper than they live, they are not there. The others swim above any depth
# when it feeds: d = dawn and dusk, n = night, g = daytime, a = any time; then ~ if it likes a moving sea, - if a calm one
WHEN = """lufer:d palamut:d istavrit:a levrek:d~ cipura:d karagoz:a~ sargoz:d~ mercan:g mirmir:n~ melanur:n- barbunya:g tekir:d mezgit:g bakalyaro:n
kefal:g- zargana:g- sardalya:n- hamsi:a- kolyoz:d uskumru:d kalkan:g dil:n pisi:d kirlangic:g iskorpit:n lipsoz:n eskina:n minekop:n~ izmarit:g kupes:a
sinarit:d akya:d sarikuyruk:d lambuka:g yaziliorkinos:d lagos:d orfoz:d iskarmoz:d kalamar:n- supya:n- ahtapot:d- sariagiz:n~ trakonya:g balon:g aslan:n
sazan:d havuz:g turna:g sudak:d tlevrek:g yayin:n kadife:d kizilkanat:g tkefal:g siraz:g biyikli:d gokkusagi:d alabalik:d gumus:g incikefali:g yilan:n"""
PELAGIC = "lufer palamut istavrit zargana sardalya hamsi kolyoz uskumru akya sarikuyruk lambuka yaziliorkinos iskarmoz kalamar gumus incikefali"

# id | bait TR | bait EN | gear TR | gear EN | how TR | how EN
HOW = """
lufer|Canlı/ölü istavrit, zargana, yaprak yemi; kaşık, rapala|Live or dead horse mackerel, garfish strips; spoons, minnows|2,4–2,7 m, 10–40 g kamış; 0,30 misina ya da 0,14 ip; 10–15 cm çelik/kalın köstek (dişleri misinayı keser)|2.4–2.7 m, 10–40 g rod; 0.30 mono or 0.14 braid; 10–15 cm wire or thick leader (its teeth cut line)|Akıntılı burunlarda gün doğumu ve batımında at-çek; tekneden zoka, kıyıdan mantarlı takım.|Spin off current-swept points at dawn and dusk; from a boat a leaded hook, from the shore a cork rig.
palamut|Çapari (tüylü), kaşık, 20–40 g jig|Feather rigs, spoons, 20–40 g jigs|2,7 m, 20–60 g kamış; 0,35 beden, 0,30 köstek; tekneden sürütme takımı|2.7 m, 20–60 g rod; 0.35 main, 0.30 leader; trolling line from a boat|Sürü su yüzünde martılarla belli olur: önüne atıp hızlı sarın. Eylül–kasım göçünde Boğaz ve Marmara.|Gulls mark the school: cast ahead of it, reel fast. Autumn migration through the Bosphorus and Marmara.
istavrit|Çapari; karides, tavuk, istavrit yaprağı|Feather rigs; shrimp, chicken, fish strips|2–4 m hafif kamış; 0,18–0,22 misina; 5–10 iğneli çapari (No 8–12), 30–80 g kurşun|2–4 m light rod; 0.18–0.22 line; 5–10 hook feather rig (no. 8–12), 30–80 g lead|Çapariyi dibe indirip yavaşça kaldırıp indirin; sürünün derinliğini bulunca orada kalın. Gece ışık altında toplanır.|Drop to the bottom, lift and lower slowly; stay at the depth of the first bite. Gathers under lights at night.
levrek|Canlı karides, kefal yavrusu, mamun, sülünes; 9–14 cm rapala, silikon|Live shrimp, small mullet, mud shrimp, razor clam; 9–14 cm minnows, soft baits|2,4–3 m, 10–40 g spin kamış; 0,14–0,18 ip + 0,30 florokarbon; surf için 4,2 m|2.4–3 m, 10–40 g spinning rod; 0.14–0.18 braid + 0.30 fluorocarbon; 4.2 m surf rod|Dalgalı, bulanık suda, dere ağızları ve köpüklü kayalıklarda; alacakaranlık en iyisi.|Rough, coloured water, river mouths and white water around rocks; best at dusk and dawn.
cipura|Mamun, boru kurdu, yengeç, midye, sülünes|Mud shrimp, tube worm, crab, mussel, razor clam|3,9–4,2 m surf ya da 3 m bolonez; 0,25–0,30 misina, 0,22–0,25 uzun köstek, No 1–4 iğne|3.9–4.2 m surf or 3 m float rod; 0.25–0.30 line, long 0.22–0.25 leader, no. 1–4 hook|Gezer kurşunlu dip takımıyla kumluk–erişte sınırına; ilk vuruşta acele etmeyin.|Running lead on the edge of sand and seagrass; don't strike at the first knock.
karagoz|Midye, karides, yengeç, ekmek hamuru|Mussel, shrimp, crab, dough|3–5 m bolonez; 0,18–0,22 misina, No 6–10 iğne, 3–8 g şamandıra|3–5 m float rod; 0.18–0.22 line, no. 6–10 hook, 3–8 g float|Kayalık diplerde, mendirek diplerinde şamandıralı; hafif dalgada iştahlanır.|Float fishing over rocks and along breakwaters; a light swell makes it feed.
sargoz|Midye, karides, yengeç, boru kurdu|Mussel, shrimp, crab, tube worm|3,5–5 m bolonez; 0,20–0,25 misina, No 4–8 iğne|3.5–5 m float rod; 0.20–0.25 line, no. 4–8 hook|Köpüklü kaya önlerinde yemleyerek; kışın lodos sonrası.|Chum the white water in front of rocks; in winter after a southerly blow.
mercan|Karides, kalamar, sülünes, tavuk göğsü|Shrimp, squid, razor clam, chicken breast|Tekneden 0,28–0,30 beden, 2–3 köstekli dip takımı, 80–200 g kurşun, No 4–8 iğne|From a boat: 0.28–0.30 line, 2–3 hook bottom rig, 80–200 g lead, no. 4–8 hooks|Kumlu–çamurlu diplerde 20–80 m; dibe değen takım hafifçe oynatılır.|Sand and mud at 20–80 m; keep the lead tapping the bottom.
mirmir|Boru kurdu, mamun, sülünes|Tube worm, mud shrimp, razor clam|3,9–4,2 m surf; 0,22 misina, uzun köstek, No 6–8 iğne|3.9–4.2 m surf rod; 0.22 line, long leader, no. 6–8 hook|Kumsallarda gece, kıyıdan 20–60 m; yazın en iyi surf balığı.|Beaches at night, 20–60 m out; the classic summer surf fish.
melanur|Ekmek, hamur, karides; küçük silikon|Bread, dough, shrimp; tiny soft baits|3–4 m bolonez ya da LRF; 0,16–0,18 misina, No 10–14 iğne|3–4 m float rod or LRF; 0.16–0.18 line, no. 10–14 hook|Kayalık kıyıda suyun üst yarısında; akşam ve gece.|Upper half of the water along rocks, evening and night.
barbunya|Boru kurdu, karides, sülünes|Tube worm, shrimp, razor clam|İnce dip takımı; 0,20–0,25 misina, No 8–10 iğne, 40–100 g kurşun|Fine bottom rig; 0.20–0.25 line, no. 8–10 hooks, 40–100 g lead|Çamurlu diplerde gündüz, yem dipte kalmalı.|Muddy bottoms by day; the bait has to lie on the bottom.
tekir|Boru kurdu, karides, midye|Tube worm, shrimp, mussel|İnce dip takımı; 0,18–0,22 misina, No 8–12 iğne|Fine bottom rig; 0.18–0.22 line, no. 8–12 hooks|Kum–taş karışık diplerde sabah ve akşamüstü.|Mixed sand and stone, morning and late afternoon.
mezgit|Karides, istavrit yaprağı, midye|Shrimp, fish strips, mussel|Tekneden 3–5 iğneli dip takımı, 100–200 g kurşun, No 4–6 iğne|From a boat: 3–5 hook bottom rig, 100–200 g lead, no. 4–6 hooks|Kışın 30–70 m çamurlu dipte; sürüyü bulunca bol verir.|In winter over mud at 30–70 m; plentiful once the shoal is found.
bakalyaro|Sardalya, istavrit yaprağı|Sardine, fish strips|Derin dip takımı, 300–500 g kurşun, No 1–2/0 iğne|Deep bottom rig, 300–500 g lead, no. 1–2/0 hooks|80 m'den derin çamurlu diplerde, çoğunlukla gece yükselir.|Mud deeper than 80 m; rises at night.
kefal|Ekmek, hamur, içi peynirli hamur|Bread, dough, cheese dough|4–5 m hafif kamış, 0,16–0,20 misina, şamandıra, No 8–12 iğne; iskeleden Kıbrıs takımı|4–5 m light rod, 0.16–0.20 line, float, no. 8–12 hook; a Cyprus rig from piers|Liman, dere ağzı ve lagünlerde yüzeyde; önce ekmekle yemleyin, sessiz olun.|Harbours, river mouths and lagoons, near the surface; chum with bread and stay quiet.
zargana|Zargana ipeği, istavrit/tavuk şeridi|Silk lure, thin fish or chicken strips|2,7–4 m kamış, su dolu şamandıra (bombarda), 1–2 m köstek|2.7–4 m rod, bubble float, 1–2 m leader|Yüzeyde yavaş sarın; ipek dişine dolanır, iğne gerekmez.|Reel slowly at the surface; silk tangles in its teeth, no hook needed.
sardalya|Küçük çapari, boş parlak iğne|Small feather rig, bare shiny hooks|Hafif kamış, No 12–16 iğneli çapari|Light rod, rig with no. 12–16 hooks|Yaz geceleri ışık altında, orta suda.|Summer nights under lights, mid-water.
hamsi|İnce çapari, boş iğne|Very fine feather rig, bare hooks|Hafif kamış, No 14–18 iğneli çapari|Light rod, rig with no. 14–18 hooks|Kışın kıyıya yanaşan sürüde; Karadeniz ve Boğaz.|Winter shoals close inshore; Black Sea and Bosphorus.
kolyoz|Çapari, küçük jig, sardalya|Feather rig, small jigs, sardine|2,4 m, 10–40 g kamış; 0,25 misina|2.4 m, 10–40 g rod; 0.25 line|Orta suda gezen sürü; yaz sonu akşamları.|Roving mid-water shoals; late-summer evenings.
uskumru|Çapari, küçük kaşık|Feather rig, small spoons|2,4 m, 10–40 g kamış; 0,25 misina|2.4 m, 10–40 g rod; 0.25 line|Marmara ve Boğaz'da artık seyrek; soğuk aylarda.|Rare now in Marmara and the Bosphorus; cold months.
kalkan|Canlı istavrit, mezgit, zargana parçası|Live horse mackerel, whiting, garfish pieces|Güçlü dip takımı, 0,45–0,50 misina, 3/0–5/0 iğne|Strong bottom rig, 0.45–0.50 line, 3/0–5/0 hooks|Karadeniz ve Boğaz ağzında kumlu dipte; ilkbaharda sığlaşır (yasak 15 Nisan'da başlar).|Sand in the Black Sea and at the Bosphorus mouth; comes shallow in spring (closed from 15 April).
dil|Boru kurdu, sülünes, karides|Tube worm, razor clam, shrimp|Surf ya da tekne dip takımı, No 6–8 uzun saplı iğne|Surf or boat bottom rig, no. 6–8 long-shank hooks|Gece, kumlu–çamurlu dipte, yem tamamen dibe yatmış.|Night, sand and mud, bait lying flat.
pisi|Boru kurdu, karides, midye|Tube worm, shrimp, mussel|Dip takımı, No 6–8 iğne|Bottom rig, no. 6–8 hooks|Kumlu koylarda yavaşça sürünen yeme gelir.|Takes a bait dragged slowly over sandy bays.
kirlangic|Karides, balık yaprağı|Shrimp, fish strips|Tekne dip takımı, No 2–4 iğne|Boat bottom rig, no. 2–4 hooks|Kumlu dipte hareketli yeme gelir.|Takes a moving bait over sand.
iskorpit|Karides, balık yaprağı|Shrimp, fish strips|Kısa köstekli dip takımı, No 4–6 iğne|Short-leader bottom rig, no. 4–6 hooks|Kayalık diplerde. Dikenleri zehirlidir: pense ve eldivenle çıkarın; batarsa dayanılır sıcak suya tutun.|Rocky bottoms. Venomous spines: use pliers and gloves; if stung, soak in water as hot as you can bear.
lipsoz|Karides, sardalya|Shrimp, sardine|Dip takımı, 0,35 misina, No 1–2 iğne|Bottom rig, 0.35 line, no. 1–2 hooks|Derin kayalıklarda. Dikenleri zehirlidir.|Deep rocks. Venomous spines.
eskina|Karides, yengeç, canlı küçük balık|Shrimp, crab, small live fish|0,35 misina, No 1–1/0 iğne|0.35 line, no. 1–1/0 hooks|Gece, oyuklu kayalıklarda; yavaş büyür, azalıyor: küçük olanı bırakın.|Night, rocks with caves; slow-growing and declining, release small ones.
minekop|Mamun, sülünes, yengeç|Mud shrimp, razor clam, crab|4,2 m surf, 0,35 misina, No 1–2/0 iğne|4.2 m surf rod, 0.35 line, no. 1–2/0 hooks|Dalgalı kumsal ve dere ağızlarında gece.|Surf beaches and river mouths at night.
izmarit|Karides, tavuk, hamur|Shrimp, chicken, dough|Hafif dip takımı, No 10–12 iğne|Light bottom rig, no. 10–12 hooks|İskele ve tekneden yıl boyu; çocuklar için iyi başlangıç.|All year from piers and boats; a good first fish for children.
kupes|Ekmek, hamur, karides|Bread, dough, shrimp|Hafif şamandıra ya da çapari, No 10–12 iğne|Light float or feather rig, no. 10–12 hooks|Orta suda sürü; ekmekle yemleyin.|Mid-water shoals; chum with bread.
sinarit|Canlı kalamar, sübye, zargana; ağır jig|Live squid, cuttlefish, garfish; heavy jigs|Tekneden 20–40 lb kamış, 0,50+ köstek|From a boat: 20–40 lb rod, 0.50+ leader|Derin taşlık sırtlarda canlı yemle yavaş sürütme.|Slow trolling of live bait over deep rocky ridges.
akya|Canlı zargana, kefal; su üstü sahte|Live garfish or mullet; topwater lures|30–60 g spin, 0,20+ ip, 0,45 köstek|30–60 g spinning rod, 0.20+ braid, 0.45 leader|Dere ağzı ve liman çıkışlarında kefal kovalarken; canlı yem şamandırasıyla da.|Hunts mullet at river mouths and harbour entrances; also with a live-bait float.
sarikuyruk|Canlı kalamar, zargana; 80–200 g jig|Live squid, garfish; 80–200 g jigs|Güçlü jig takımı, 0,30+ ip, 0,60 köstek|Strong jigging gear, 0.30+ braid, 0.60 leader|Derin burun ve batıklarda dikey jig.|Vertical jigging at deep points and wrecks.
lambuka|Küçük tüylü sahte, sardalya|Small feather lures, sardine|10–30 g spin, 0,35 köstek|10–30 g spinning rod, 0.35 leader|Açıkta yüzen cisimlerin altında; sonbaharda.|Under floating objects offshore; autumn.
yaziliorkinos|15–40 g jig, küçük kaşık|15–40 g jigs, small spoons|20–60 g spin, 0,18+ ip, 0,40 köstek|20–60 g spinning rod, 0.18+ braid, 0.40 leader|Yüzeyde kaynayan sürüye uzaktan atıp çok hızlı sarın.|Cast into surface boils and reel as fast as you can.
lagos|Canlı kupes, izmarit, kalamar|Live bogue, picarel, squid|Güçlü tekne takımı, 0,60+ köstek, 4/0–6/0 iğne|Strong boat gear, 0.60+ leader, 4/0–6/0 hooks|Taşlık–kumluk sınırında canlı yemle.|Live bait where rock meets sand.
orfoz|—|—|—|—|Avlanması yasaktır. Takılırsa suda, yormadan bırakın.|May not be caught. Release it in the water, quickly.
iskarmoz|Rapala, kaşık, canlı zargana|Minnows, spoons, live garfish|10–40 g spin, kalın köstek|10–40 g spinning rod, thick leader|Akşam kıyı ışıklarında; dişlerine dikkat.|Evenings around shore lights; mind the teeth.
kalamar|Kalamar zokası (egi) 2,0–3,5|Squid jigs (egi) 2.0–3.5|2,4–2,7 m egi kamışı, 0,6–0,8 PE ip, 0,25 florokarbon|2.4–2.7 m egi rod, PE 0.6–0.8 braid, 0.25 fluorocarbon|Gece ışıklı iskelelerde; çek-bırak, düşerken alır.|Lit piers at night; twitch and let it sink, it takes on the drop.
supya|Egi, karides görünümlü zoka|Egi, shrimp-shaped jigs|2,4 m egi kamışı, 0,8 PE ip|2.4 m egi rod, PE 0.8 braid|Kumlu–erişteli dipte yavaş; ilkbaharda sığlaşır.|Slowly over sand and seagrass; shallow in spring.
ahtapot|Yengeç, ahtapot zokası|Crab, octopus jig|Kalın el oltası|Heavy handline|Taşlık dipte sürükleyerek; dibe yapışmadan kaldırın.|Drag over stones; lift before it clamps down.
sariagiz|Canlı kefal, sübye, sardalya|Live mullet, cuttlefish, sardine|Güçlü surf ya da tekne takımı, 0,40+ misina|Strong surf or boat gear, 0.40+ line|Nehir ağızlarında gece.|River mouths at night.
trakonya|—|—|—|—|Hedef balık değildir. Sırt ve solungaç dikenleri zehirlidir: elle tutmayın, misinayı kesin; batarsa sıcak suya tutup hekime gidin.|Not a target. Venomous dorsal and gill spines: don't touch it, cut the line; if stung, hot water and see a doctor.
balon|—|—|—|—|Zehirlidir (tetrodotoksin), pişirince de geçmez: yemeyin. Çenesi parmak ve misina koparır.|Poisonous (tetrodotoxin), also when cooked: never eat it. Its jaws cut line and fingers.
aslan|Karides, küçük jig|Shrimp, small jigs|Hafif dip takımı; eldiven, pense|Light bottom rig; gloves, pliers|İstilacı türdür. Dikenleri zehirli, eti dikenleri kesilince yenir.|Invasive. Venomous spines; edible once they are cut off.
sazan|Mısır, hamur, boili, solucan|Sweetcorn, dough, boilies, worms|3,6 m 2,75–3 lb sazan kamışı, 0,28–0,35 misina, saç köstek (hair rig) ya da tel yemlik, No 4–8 iğne|3.6 m 2.75–3 lb carp rod, 0.28–0.35 line, hair rig or cage feeder, no. 4–8 hook|Aynı noktayı düzenli yemleyin; ilık, bulutlu günler ve alacakaranlık.|Bait one spot regularly; mild cloudy days and twilight.
havuz|Solucan, mısır, hamur|Worms, corn, dough|4–6 m hafif kamış, 0,16–0,20 misina, No 8–12 iğne|4–6 m light rod, 0.16–0.20 line, no. 8–12 hook|Sazlık kenarında şamandıralı. İstilacıdır; başka suya taşımayın.|Float beside reeds. Invasive: never move it to other waters.
turna|Kaşık, döner kaşık, 9–15 cm sahte, ölü yem balığı (iç suda canlı balık yem yasak)|Spoons, spinners, 9–15 cm lures, dead bait (live fish are forbidden as bait inland)|2,4 m 10–40 g spin, 0,14+ ip, çelik köstek|2.4 m 10–40 g spinning rod, 0.14+ braid, wire leader|Sazlık ağızlarında duraklayarak sarın; sonbahar en iyisi.|Stop-and-go along reed edges; best in autumn.
sudak|7–12 cm silikon, ölü küçük balık (canlısı yasak)|7–12 cm soft baits, small dead fish (live ones are forbidden)|2,4 m 5–25 g spin, 0,12 ip, 0,28 florokarbon|2.4 m 5–25 g spinning rod, 0.12 braid, 0.28 fluorocarbon|Sert dipli kırılmalarda, dibe değdirerek; alacakaranlık ve gece.|Hop along hard drop-offs at dusk and at night.
tlevrek|Solucan, 3–5 cm silikon, küçük döner kaşık|Worms, 3–5 cm soft baits, small spinners|2,1 m 1–10 g hafif spin, 0,08–0,10 ip|2.1 m 1–10 g light rod, 0.08–0.10 braid|Batık dal ve iskele çevresinde sürü halinde; dipte drop shot.|Shoals around sunken branches and jetties; drop shot near the bottom.
yayin|Solucan demeti, sülük, ölü balık (canlısı yasak)|Bunches of worms, leeches, dead fish (live ones are forbidden)|Güçlü kamış, 0,50+ misina, 4/0–8/0 iğne|Strong rod, 0.50+ line, 4/0–8/0 hooks|Sıcak yaz geceleri, derin çukur ve eski dere yataklarında.|Warm summer nights, deep holes and old river beds.
kadife|Solucan, mısır, ekmek|Worms, corn, bread|Hafif şamandıra, 0,18–0,22 misina, No 8–10 iğne|Light float, 0.18–0.22 line, no. 8–10 hook|Bitkili, durgun kenarlarda sabah erken.|Weedy still margins, early morning.
kizilkanat|Ekmek, kurtçuk, solucan|Bread, maggots, worms|Hafif şamandıra, 0,14 misina, No 12–16 iğne|Light float, 0.14 line, no. 12–16 hook|Yüzeye yakın, sazlık önünde.|Near the surface in front of reeds.
tkefal|Çekirge, ekmek, dut, küçük kaşık|Grasshoppers, bread, mulberries, small spinners|2,1–2,7 m hafif spin, 0,18 misina|2.1–2.7 m light spinning rod, 0.18 line|Akarsu ağızları ve gölgeli kıyılarda, sessizce.|Inflows and shaded banks, quietly.
siraz|Hamur, solucan, yosun|Dough, worms, algae|Hafif dip takımı, 0,18–0,22 misina|Light bottom rig, 0.18–0.22 line|Taşlı dipte, akarsu girişlerinde.|Stony bottoms and inflows.
biyikli|Solucan, peynir, hamur|Worms, cheese, dough|Dip takımı, 0,22–0,28 misina|Bottom rig, 0.22–0.28 line|Akıntılı, çakıllı kesimlerde.|Gravel with some current.
gokkusagi|Alabalık hamuru, solucan, 2–5 g kaşık|Trout dough, worms, 2–5 g spoons|1,8–2,1 m UL kamış, 0,14–0,16 misina|1.8–2.1 m UL rod, 0.14–0.16 line|Soğuk aylarda yavaş sarın; barajda kafeslerden kaçanlar çevrede kalır.|Slow retrieve in the cold months; escapees stay near the fish farms.
alabalik|Akarsuda yalnız yapay yem: sinek, 1–4 g döner kaşık; gölde solucan da olur|Rivers: artificial bait only, flies, 1–4 g spinners; in lakes worms too|1,6–2 m UL ya da sinek takımı, iğne tırnağı ezik|1.6–2 m UL or fly gear, barbless hook|Akıntıya karşı yürüyün; tutup bırakın.|Walk upstream; catch and release.
gumus|Çok ince iğne, hamur|Tiny hooks, dough|Hafif kamış, No 16–18 iğne|Light rod, no. 16–18 hook|İskelelerde sürü halinde; iyi yem balığı.|Shoals at jetties; good bait.
incikefali|Hamur, küçük kaşık|Dough, small spinners|Hafif kamış, 0,16 misina|Light rod, 0.16 line|Yalnızca Van Gölü havzasında yaşar; ilkbaharda derelere göçerken yasaktır.|Lives only in the Lake Van basin; closed during its spring run.
yilan|—|—|—|—|Avlanması yasaktır. Takılırsa misinayı kesip bırakın.|May not be caught. Cut the line and release it.
"""

# id | kind (sea, spot, lake) | Turkish | English | lat, lon | fish | about TR | about EN | rules TR | rules EN
# seas have boxes w,s,e,n after the position, the smallest one that holds the tapped point wins; lakes the outline's name(s) after "="
DAM_TR = "İçme suyu barajı: akaryakıtlı motor yasak, su alma yapısına 300 m'den fazla yaklaşılmaz; ayrıca işletmenin koruma kuralları geçerlidir."
DAM_EN = "Drinking-water reservoir: no fuel engines, keep 300 m from the intake; the operator's protection rules apply too."
WATER = f"""
karadeniz|sea|Karadeniz|Black Sea|42.0,32.0|27.5,40.9,42,47|hamsi istavrit palamut lufer mezgit kalkan barbunya zargana kefal levrek iskorpit minekop pisi lipsoz|Tuzluluğu düşük; 150–200 m'nin altı oksijensizdir, balık üstte yaşar. Hamsi kışın, palamut ve lüfer sonbaharda.|Low salinity; below 150–200 m there is no oxygen, so fish live above. Anchovy in winter, bonito and bluefish in autumn.||
bogaz|sea|İstanbul Boğazı|Bosphorus|41.12,29.07|28.965,40.99,29.17,41.25|lufer palamut istavrit levrek kefal zargana izmarit iskorpit kolyoz hamsi mezgit karagoz kalamar|Üstte Karadeniz'den, altta Marmara'dan akan iki akıntı. Göç balıkları eylül–aralıkta geçer.|Two currents: Black Sea water above, Marmara water below. Migrating fish pass from September to December.|Gemilerin trafik ayırım şeridinde avlanmak yasak (Eylül 2026). Akıntı güçlü; askerî ve yasak bölgelere yaklaşmayın.|Fishing in the ships' traffic lanes is forbidden (since September 2026). Strong currents; keep away from military and closed zones.
marmara|sea|Marmara Denizi|Sea of Marmara|40.72,28.2|26.9,40.3,30.0,41.08|istavrit lufer palamut mezgit levrek kefal karagoz izmarit barbunya tekir dil zargana sardalya kirlangic iskorpit kalamar trakonya bakalyaro uskumru pisi lipsoz|Üst 20–25 m Karadeniz suyu, altı tuzlu Akdeniz suyu; kuzeydeki çukurlar 1.200 m'yi aşar. Lüfer ve palamut sonbaharda, mezgit kışın.|The top 20–25 m are Black Sea water, below it is salty Mediterranean water; the northern basins pass 1,200 m. Bluefish and bonito in autumn, whiting in winter.||
izmit|sea|İzmit Körfezi|Gulf of İzmit|40.73,29.6|29.32,40.66,29.96,40.82|istavrit kefal mezgit izmarit levrek lufer zargana tekir|Sanayi ve liman trafiği yoğun; doğu ucu sığ ve durgundur.|Busy with industry and ports; the eastern end is shallow and still.|Osmangazi Köprüsü ayaklarına 500 m'den fazla yaklaşmak yasak. Kirli kesimlerden tutulan balığı yemeyin.|Keep 500 m from the Osmangazi Bridge piers. Don't eat fish from polluted stretches.
gemlik|sea|Gemlik Körfezi|Gulf of Gemlik|40.4,28.9|28.6,40.33,29.2,40.52|istavrit mezgit karagoz tekir izmarit levrek lufer kalamar|Güney kıyısı çabuk derinleşir.|The south shore drops off quickly.||
erdek|sea|Erdek ve Bandırma Körfezi|Erdek and Bandırma bays|40.4,27.8|27.4,40.3,28.15,40.55|cipura karagoz levrek istavrit tekir barbunya dil kalamar supya|Kumlu, erişteli sığlıklar; Kapıdağ'ın kuzeyi taşlık.|Sand and seagrass shallows; rocky north of Kapıdağ.||
canakkale|sea|Çanakkale Boğazı|Dardanelles|40.15,26.4|26.13,39.98,26.95,40.5|lufer palamut kolyoz sardalya istavrit levrek cipura karagoz sinarit kalamar akya|Güçlü akıntı; Ege ve Marmara balıkları birlikte bulunur.|Strong current; Aegean and Marmara fish together.|Gemilerin trafik ayırım şeridinde ve 1915 Çanakkale Köprüsü çevresinde avlanmak yasak (Eylül 2026); askerî yasak bölgeler var.|Fishing in the ships' traffic lanes and around the 1915 Çanakkale Bridge is forbidden (since September 2026); military zones.
saros|sea|Saros Körfezi|Gulf of Saros|40.5,26.5|25.9,40.3,26.95,40.75|cipura karagoz sargoz mercan sinarit levrek melanur barbunya kalamar supya sarikuyruk ahtapot bakalyaro lipsoz|Temiz, akıntıyla kendini yenileyen körfez; ortası 600 m'yi aşar.|Clean, current-flushed gulf; over 600 m deep in the middle.||
ege|sea|Ege Denizi|Aegean Sea|38.6,26.2|25,36.6,28.3,40.75|cipura levrek karagoz sargoz mercan mirmir melanur barbunya tekir sardalya kolyoz kupes sinarit akya sarikuyruk lagos kalamar supya ahtapot iskorpit orfoz bakalyaro uskumru lipsoz|Girintili kıyı, erişte çayırları ve taşlıklar: tür çeşitliliği yüksek.|Indented coast, seagrass meadows and rocks: many species.||
izmirk|sea|İzmir Körfezi|Gulf of İzmir|38.5,26.85|26.6,38.33,27.18,38.75|cipura levrek kefal sardalya kupes karagoz mirmir barbunya supya kalamar istavrit|Orta ve dış körfez balıkça zengin; Gediz ağzı sığ ve bulanık.|The middle and outer gulf are rich; shallow and murky off the Gediz mouth.|İç körfez (İnciraltı–Bostanlı hattının doğusu) avcılığa kapalıdır.|The inner bay (east of the İnciraltı–Bostanlı line) is closed to fishing.
kusadasi|sea|Kuşadası Körfezi|Gulf of Kuşadası|37.85,27.05|26.8,37.6,27.35,38.05|cipura karagoz mercan mirmir levrek lagos akya kalamar supya barbunya|Küçük Menderes ağzı ve kumsallar surf için uygundur.|The Küçük Menderes mouth and beaches suit surf fishing.|Dilek Yarımadası millî parkında ayrı kurallar vardır.|The Dilek Peninsula national park has its own rules.
akdeniz|sea|Akdeniz|Mediterranean Sea|36.0,31.5|27.5,34.5,36.4,37.2|cipura mercan lagos sinarit akya sarikuyruk lambuka yaziliorkinos iskarmoz mirmir sargoz barbunya kupes kalamar ahtapot aslan balon orfoz|Sıcak ve berrak; Kızıldeniz'den gelen türler artıyor. Balon balığı yenmez.|Warm and clear; more and more Red Sea species. Never eat pufferfish.||
antalyak|sea|Antalya Körfezi|Gulf of Antalya|36.6,30.9|30.4,36.2,32.1,36.95|cipura mercan mirmir lagos akya sarikuyruk lambuka yaziliorkinos iskarmoz sargoz kupes kalamar aslan balon trakonya|Batısı dik ve derin (Beydağları önü), doğusu kumsal. Sonbahar lambuka ve yazılı orkinos zamanı.|Steep and deep in the west, sandy in the east. Autumn is for mahi-mahi and little tunny.||
m_galata|spot|Galata Köprüsü|Galata Bridge|41.0198,28.9732||istavrit izmarit kefal lufer zargana|İstanbul'un en bilinen kıyı merası; çapariyle istavrit yıl boyu.|Istanbul's best-known spot; horse mackerel on feathers all year.||
m_sarayburnu|spot|Sarayburnu|Sarayburnu|41.0158,28.9862||lufer istavrit palamut levrek zargana|Üç akıntının buluştuğu burun; sonbaharda çinekop ve lüfer.|A point where three currents meet; bluefish in autumn.||
m_rumeli|spot|Rumelihisarı – Bebek|Rumelihisarı – Bebek|41.0823,29.056||lufer palamut istavrit kolyoz zargana|Boğaz'ın en dar yeri, akıntı çok güçlü: ağır kurşun gerekir.|The narrowest part, very strong current: use heavy leads.||
m_yenikoy|spot|İstinye – Yeniköy|İstinye – Yeniköy|41.1165,29.0665||istavrit lufer levrek kefal kalamar|Koy ağzı ve rıhtımlar; gece ışık altında kalamar.|Bay mouth and quays; squid under lights at night.||
m_sariyer|spot|Sarıyer – Rumeli Kavağı|Sarıyer – Rumeli Kavağı|41.1745,29.066||lufer palamut istavrit mezgit kalkan levrek|Göçün ilk durağı; tekneyle palamut ve lüfer.|First stop of the migration; bonito and bluefish by boat.||
m_kavak|spot|Anadolu Kavağı|Anadolu Kavağı|41.1735,29.0885||istavrit lufer palamut iskorpit karagoz|Taşlık kıyı; ilerisi askerî bölge.|Rocky shore; military zone beyond.||
m_kandilli|spot|Kandilli – Çengelköy|Kandilli – Çengelköy|41.071,29.056||lufer istavrit izmarit kefal kolyoz|Kandilli burnunda anafor balığı tutar.|Fish hold in the eddy off Kandilli point.||
m_uskudar|spot|Üsküdar – Salacak|Üsküdar – Salacak|41.0205,29.007||istavrit lufer kefal zargana levrek|Rıhtımdan çapari ve at-çek.|Feather rigs and spinning from the quay.||
m_moda|spot|Moda – Caddebostan|Moda – Caddebostan|40.969,29.035||istavrit kefal levrek karagoz zargana mirmir|Mendirek ve kayalık dolgu; hafif takım.|Breakwaters and rock fill; light tackle.||
m_adalar|spot|Adalar çevresi|Princes' Islands|40.868,29.085||karagoz istavrit lufer izmarit levrek mezgit eskina|Taşlık burunlar; kışın 40–70 m'de mezgit.|Rocky points; whiting at 40–70 m in winter.||
m_yenikapi|spot|Yenikapı – Yedikule|Yenikapı – Yedikule|40.998,28.94||istavrit kefal levrek izmarit tekir|Dolgu kayalıkları; lodosta tehlikeli.|Rock fill; dangerous in a southerly.||
m_yesilkoy|spot|Yeşilköy – Florya|Yeşilköy – Florya|40.955,28.81||levrek kefal mirmir dil istavrit|Sığ kumluk; dalgalı havada levrek.|Shallow sand; bass in rough weather.||
m_bcekmece|spot|Büyükçekmece sahili|Büyükçekmece shore|41.004,28.575||levrek kefal dil istavrit karagoz|Mimar Sinan Köprüsü ağzı ve mendirek.|The bridge outlet and breakwater.||
m_silivri|spot|Silivri – Kumburgaz|Silivri – Kumburgaz|41.063,28.25||levrek dil mirmir istavrit karagoz|Uzun kumsallar: surf.|Long beaches: surf casting.||
m_karaburun|spot|Karaburun (İstanbul)|Karaburun (Istanbul)|41.351,28.686||levrek istavrit lufer kalkan minekop kefal|Karadeniz'in dalgalı burnu; sonbaharda çinekop.|Rough Black Sea headland; young bluefish in autumn.||
m_kilyos|spot|Kilyos – Rumelifeneri|Kilyos – Rumelifeneri|41.2465,29.05||levrek lufer istavrit kalkan minekop|Kumsalda surf, taşlıkta at-çek; dip akıntısına dikkat.|Surf from the beach, spinning from rocks; beware of rip currents.||
m_riva|spot|Riva ağzı|Riva river mouth|41.2245,29.217||levrek kefal minekop istavrit|Dere ağzı; yağmur sonrası bulanık suda levrek.|River mouth; bass in coloured water after rain.||
m_sile|spot|Şile – Ağva|Şile – Ağva|41.179,29.61||levrek istavrit lufer karagoz mezgit minekop|Liman mendireği ve Ağva dere ağızları.|Harbour breakwater and the Ağva river mouths.||
m_eskihisar|spot|Eskihisar – Darıca|Eskihisar – Darıca|40.768,29.42||istavrit lufer izmarit karagoz mezgit|Körfez ağzı, çabuk derinleşir.|Mouth of the gulf, drops off quickly.||
m_karamursel|spot|Karamürsel – Değirmendere|Karamürsel – Değirmendere|40.7,29.63||istavrit kefal izmarit levrek mezgit|Rıhtım ve iskeleler.|Quays and piers.||
m_kefken|spot|Kefken – Kerpe|Kefken – Kerpe|41.168,30.21||levrek istavrit lufer karagoz iskorpit kalkan|Taşlık burunlar ve Kefken Adası önü.|Rocky points and off Kefken Island.||
m_karasu|spot|Karasu – Sakarya ağzı|Karasu – Sakarya mouth|41.128,30.655||levrek kefal minekop istavrit kalkan|Nehir ağzı ve kumsal; ilkbahar ve sonbahar.|River mouth and beach; spring and autumn.||
m_yalova|spot|Yalova – Çınarcık|Yalova – Çınarcık|40.65,29.13||istavrit mezgit karagoz tekir lufer|Kıyıdan hemen sonra derinleşir.|Deep water close to the shore.|Yalova İDO iskelesi avcılığa kapalıdır.|The Yalova İDO pier is closed to fishing.
m_foca|spot|Foça|Foça|38.68,26.74||cipura karagoz sinarit mercan melanur kalamar levrek|Ada araları ve taşlık burunlar.|Between the islands and rocky points.|Akdeniz foku koruma alanlarında sınırlama vardır.|Restrictions in the monk seal protection areas.
m_karaburuni|spot|Karaburun (İzmir)|Karaburun (İzmir)|38.665,26.5||karagoz sargoz sinarit sarikuyruk levrek ahtapot kalamar|Dik, taşlık ve akıntılı; at-çek ve jig.|Steep, rocky, with current; spinning and jigging.||
m_urla|spot|Urla – Çeşmealtı|Urla – Çeşmealtı|38.385,26.77||cipura karagoz mirmir supya kalamar kefal|Sığ ve korunaklı; ilkbaharda sübye.|Shallow and sheltered; cuttlefish in spring.||
m_cesme|spot|Çeşme – Alaçatı|Çeşme – Alaçatı|38.26,26.29||cipura karagoz sargoz mercan akya sarikuyruk kalamar|Rüzgârlı burunlar; akşam at-çek.|Windy points; spinning in the evening.||
m_seferihisar|spot|Sığacık – Ürkmez|Sığacık – Ürkmez|38.17,26.8||cipura karagoz mirmir levrek mercan kalamar|Koylar ve kumsallar.|Bays and beaches.||
m_dikili|spot|Dikili – Çandarlı|Dikili – Çandarlı|39.03,26.84||cipura levrek mirmir karagoz supya mercan|Kumlu–erişteli geniş sığlık.|Wide shallows of sand and seagrass.||
m_ayvalik|spot|Ayvalık adaları|Ayvalık islands|39.33,26.6||cipura karagoz mercan sardalya kalamar ahtapot|Ada araları, mercanlı derinlikler.|Between the islands; coralligenous depths.||
m_pamucak|spot|Pamucak|Pamucak|37.945,27.26||levrek cipura mirmir kefal minekop|Küçük Menderes ağzı; surf.|Mouth of the Küçük Menderes; surf.||
m_antliman|spot|Antalya Limanı – Konyaaltı|Antalya harbour – Konyaaltı|36.84,30.62||cipura mirmir akya iskarmoz kupes sargoz yaziliorkinos|Derinlik kıyıya çok yakın; mendirekte yazılı orkinos.|Deep water close in; little tunny from the breakwater.||
m_lara|spot|Lara falezleri|Lara cliffs|36.85,30.79||sargoz karagoz lagos iskarmoz melanur kalamar|Falez dipleri; kayma tehlikesi var.|At the foot of the cliffs; slippery.||
m_kemer|spot|Kemer – Tekirova|Kemer – Tekirova|36.59,30.58||sinarit lagos sarikuyruk mercan sargoz akya|Dik iniş; tekneden jig.|Steep drop; jigging from a boat.||
m_manavgat|spot|Manavgat ağzı – Side|Manavgat mouth – Side|36.74,31.49||levrek akya kefal cipura mirmir sariagiz|Soğuk nehir suyu denize karışır; akşam akya ve levrek.|Cold river water meets the sea; leerfish and bass at dusk.||
m_alanya|spot|Alanya|Alanya|36.53,31.98||mercan lagos lambuka yaziliorkinos kupes sarikuyruk|Kale burnu ve açıkta lambuka.|The castle point; mahi-mahi offshore.||
m_finike|spot|Finike – Kaş|Finike – Kaş|36.2,29.9||lagos sinarit sarikuyruk mercan lambuka orfoz|Derin, taşlık ve berrak.|Deep, rocky, clear.|Kaş–Kekova özel koruma bölgesinde ayrı kurallar vardır.|The Kaş–Kekova protected area has its own rules.
sapanca|lake|Sapanca Gölü|Lake Sapanca|=Sapanca Gölü|~55 m|turna yayin sazan tlevrek kizilkanat kadife tkefal gumus havuz|Kuzey ve batıdaki sazlıklar turna ve sazan, derin orta kesim yayın verir.|Pike and carp along the northern and western reeds, catfish in the deep middle.|İSU su alma yapılarının 300 m çevresi kapalıdır; akaryakıtlı motor yasak.|Closed within 300 m of the water intakes; no fuel engines.
iznik|lake|İznik Gölü|Lake İznik|=İznik Gölü|65–80 m|gumus sazan yayin tkefal kizilkanat havuz|Türkiye'nin 5. büyük doğal gölü; gümüş balığı boldur.|The country's fifth-largest natural lake; full of sand smelt.||
uluabat|lake|Uluabat Gölü|Lake Uluabat|=Uluabat Gölü|~3 m|turna sazan yayin kizilkanat havuz kadife|Çok sığ ve bulanık; ilkbaharda su yükselince sazlıklar.|Very shallow and murky; the reeds when the water rises in spring.|Ramsar alanı: kuş üreme bölgelerine girmeyin.|Ramsar site: stay out of the bird breeding areas.
manyas|lake|Manyas (Kuş) Gölü|Lake Manyas (Kuş)|=Manyas Kuşgölü|~4 m|sazan turna yayin havuz kizilkanat|Sığ, besince zengin.|Shallow and rich.|Kuş Cenneti millî parkında avlanılmaz.|No fishing in the Kuşcenneti national park.
bcekmece|lake|Büyükçekmece Gölü|Lake Büyükçekmece|=Büyükçekmece Gölü|~8 m|sazan turna sudak kizilkanat havuz kefal|Bentle denizden ayrılmış sığ göl.|Shallow lake cut off from the sea by a dam.|{DAM_TR}|{DAM_EN}
kcekmece|lake|Küçükçekmece Gölü|Lake Küçükçekmece|=Küçükçekmece Gölü|~20 m|kefal levrek sazan havuz gumus|Denize açılan acı sulu lagün; dere ağızlarında kefal.|A brackish lagoon open to the sea; mullet at the inflows.|Kirlilik yüksek: tutulan balığı yemeyin.|Heavily polluted: don't eat the fish.
terkos|lake|Terkos (Durusu) Gölü|Lake Terkos (Durusu)|=Durugöl|~11 m|turna sazan sudak tlevrek kizilkanat yayin kadife|Sazlıklarla çevrili, İstanbul'un en iyi turna sularından.|Ringed by reeds, one of Istanbul's best pike waters.|{DAM_TR}|{DAM_EN}
omerli|lake|Ömerli Barajı|Ömerli Reservoir|=Ömerli Baraj Gölü|~45 m|sazan turna sudak havuz tkefal yayin|Girintili kıyılar; ilkbahar ve sonbahar.|Many inlets; spring and autumn.|{DAM_TR}|{DAM_EN}
darlik|lake|Darlık Barajı|Darlık Reservoir|=Darlık Baraj Gölü|~50 m|sazan havuz tkefal turna|Orman içinde, dik kıyılı.|In the forest, with steep banks.|{DAM_TR}|{DAM_EN}
alibey|lake|Alibeyköy Barajı|Alibeyköy Reservoir|=Alibey Baraj Gölü|~22 m|sazan havuz turna kizilkanat|Şehre en yakın baraj gölü.|The reservoir closest to the city.|{DAM_TR}|{DAM_EN}
sazlidere|lake|Sazlıdere Barajı|Sazlıdere Reservoir|=Sazlıdere Baraj Gölü|~20 m|sazan sudak havuz turna|Uzun ve dar; kuzey kolları daha sığ.|Long and narrow; the northern arms are shallower.|{DAM_TR}|{DAM_EN}
elmali|lake|Elmalı Barajı|Elmalı Reservoir|=Elmalı-2 Baraj Gölü|~28 m|sazan havuz kizilkanat|Küçük, orman kıyılı.|Small, with wooded banks.|{DAM_TR}|{DAM_EN}
yuvacik|lake|Yuvacık Barajı|Yuvacık Reservoir|=Yuvacık Baraj Gölü|~90 m|alabalik tkefal sazan|Kirazdere vadisinde, soğuk ve derin.|Cold and deep, in the Kirazdere valley.|{DAM_TR} Baraja akan derelerin bir kısmı tamamen kapalıdır.|{DAM_EN} Some of the streams feeding it are fully closed.
poyrazlar|lake|Poyrazlar Gölü|Lake Poyrazlar|=Poyrazlar Gölü|~8 m|sazan turna kizilkanat kadife|Tabiat parkı içinde küçük göl.|Small lake in a nature park.||
taskisigi|lake|Taşkısığı Gölü|Lake Taşkısığı|=Taşkısığı Gölü|~5 m|sazan turna kizilkanat havuz|Sazlıklı, sığ.|Reedy and shallow.||
abant|lake|Abant Gölü|Lake Abant|=Abant Gölü|~18 m|alabalik|Yalnız burada yaşayan Abant alabalığıyla bilinir.|Known for the Abant trout, found only here.|Tabiat parkıdır; avlanma izne ve özel kurallara bağlıdır.|A nature park; fishing needs a permit and has its own rules.
mogan|lake|Mogan Gölü|Lake Mogan|=Mogan Gölü|~4 m|sazan turna kadife havuz gumus|Gölbaşı'nda sığ, sazlıklı göl.|Shallow reedy lake at Gölbaşı.|Kuş koruma alanlarına girmeyin.|Stay out of the bird protection areas.
eymir|lake|Eymir Gölü|Lake Eymir|=Eymir Gölü@39.8|~6 m|sazan turna kadife havuz gumus|ODTÜ arazisinde; giriş kurallıdır.|On METU land; entry has rules.|Avlanma ODTÜ'nün iznine bağlıdır.|Fishing depends on METU's permission.
kurtbogazi|lake|Kurtboğazı Barajı|Kurtboğazı Reservoir|=Kurtboğazı Baraj Gölü|~42 m|sazan tkefal turna havuz|Kızılcahamam yolu üzerinde.|On the Kızılcahamam road.|{DAM_TR}|{DAM_EN}
camlidere|lake|Çamlıdere Barajı|Çamlıdere Reservoir|=Çamlıdere Baraj Gölü|~100 m|sazan alabalik tkefal gokkusagi|Ankara'nın en büyük içme suyu barajı; derin ve soğuk.|Ankara's largest drinking-water reservoir; deep and cold.|{DAM_TR}|{DAM_EN}
asartepe|lake|Asartepe Barajı|Asartepe Reservoir|=Asartepe Baraj Gölü|~30 m|sazan havuz tkefal|Ayaş'ta sulama barajı.|Irrigation reservoir at Ayaş.||
sariyar|lake|Sarıyar Barajı|Sarıyar Reservoir|=Sarıyar Baraj Gölü|~80 m|sazan yayin sudak turna tkefal biyikli havuz|Sakarya üzerinde; iri yayın ve sazanıyla bilinir.|On the Sakarya; known for big catfish and carp.||
gokcekaya|lake|Gökçekaya Barajı|Gökçekaya Reservoir|=Gökçekaya Baraj Gölü|~110 m|sazan yayin gokkusagi tkefal biyikli|Kanyon içinde, kıyıları dik.|In a canyon with steep banks.||
hirfanli|lake|Hirfanlı Barajı|Hirfanlı Reservoir|=Hirfanlı Barajı|~60 m|sudak sazan yayin havuz gumus tkefal|Kızılırmak üzerinde geniş göl; sudak için en bilinen sulardan.|A broad lake on the Kızılırmak; famous for zander.||
kesikkopru|lake|Kesikköprü Barajı|Kesikköprü Reservoir|=Kesikköprü Baraj Gölü|~42 m|sudak sazan gokkusagi yayin tkefal|Hirfanlı'nın hemen altında, suyu daha soğuk.|Just below Hirfanlı, with colder water.||
kapulukaya|lake|Kapulukaya Barajı|Kapulukaya Reservoir|=Kapulukaya Baraj Gölü|~44 m|sazan sudak yayin havuz tkefal|Kırıkkale yakınında, uzun ve dar.|Near Kırıkkale, long and narrow.||
tuz|lake|Tuz Gölü|Lake Tuz|=Tuz Gölü@38.8|<1 m||Aşırı tuzlu: balık yaşamaz.|Hypersaline: no fish.||
gumuldur|lake|Tahtalı Barajı|Tahtalı Reservoir|=Tahtalı Baraj Gölü|~45 m||İzmir'in içme suyu; sazan ve kefal türleri yaşar.|İzmir's drinking water; carp and chub live here.|Avcılığa tamamen kapalıdır.|Fully closed to fishing.
golcukode|lake|Gölcük Gölü (Ödemiş)|Lake Gölcük (Ödemiş)|=Gölcük|~8 m|sazan kadife kizilkanat|Bozdağ'da, 1.050 m yükseklikte.|On Bozdağ, at 1,050 m.||
beydag|lake|Beydağ Barajı|Beydağ Reservoir|=Beydağ Baraj Gölü|su düşükken ~25 m/~25 m at low water|sazan tkefal havuz|Küçük Menderes üzerinde.|On the Küçük Menderes.||
guzelhisar|lake|Güzelhisar Barajı|Güzelhisar Reservoir|=Güzelhisar Baraj Gölü|~70 m|sazan tkefal havuz|Aliağa'nın doğusunda.|East of Aliağa.|{DAM_TR}|{DAM_EN}
demirkopru|lake|Demirköprü Barajı|Demirköprü Reservoir|=Demirköprü Baraj Gölü|~60 m|sudak sazan yayin havuz gumus|Gediz üzerinde; sudak ve sazan.|On the Gediz; zander and carp.||
marmarag|lake|Marmara Gölü|Lake Marmara|=Marmara Gölü|kurudu/dried||Son yıllarda büyük ölçüde kurudu.|Has largely dried up in recent years.||
bafa|lake|Bafa Gölü|Lake Bafa|=Bafa Gölü|~20 m|kefal levrek yilan gumus|Eskiden denizin parçası; suyu acı.|Once part of the sea; brackish.|Tabiat parkıdır.|A nature park.
koycegiz|lake|Köyceğiz Gölü|Lake Köyceğiz|=Köyceğiz Gölü|~32 m|kefal levrek yilan cipura sazan|Dalyan'la denize bağlı.|Linked to the sea through Dalyan.|Özel çevre koruma bölgesidir; dalyan kanallarında sınırlama vardır.|A special protection area; restrictions in the channels.
oymapinar|lake|Oymapınar Barajı|Oymapınar Reservoir|=Oymapınar Baraj Gölü|~150 m|sazan alabalik gokkusagi tkefal|Kanyonda, soğuk ve turkuaz.|In a canyon, cold and turquoise.||
manavgatb|lake|Manavgat Barajı|Manavgat Reservoir|=Manavgat Barajı ve Hidroelektrik Santrali|~25 m|gokkusagi alabalik kefal tkefal|Oymapınar'ın altında, soğuk su.|Below Oymapınar, cold water.||
karacaoren1|lake|Karacaören I Barajı|Karacaören I Reservoir|=Karacaören I Baraj Gölü|~75 m|sazan havuz gokkusagi tkefal sudak|Aksu üzerinde; kafes çiftlikleri çevresinde alabalık.|On the Aksu; trout around the fish farms.||
karacaoren2|lake|Karacaören II Barajı|Karacaören II Reservoir|=Karacaören-2 Baraj Gölü|~45 m|gokkusagi sazan tkefal|Birinci barajın altında, daha soğuk.|Below the first dam, colder.||
alakir|lake|Alakır Barajı|Alakır Reservoir|=Alakır Baraj Gölü|~40 m|sazan tkefal gokkusagi|Kumluca'nın kuzeyinde.|North of Kumluca.||
dim|lake|Dim Barajı|Dim Reservoir|=Dim Baraj Gölü|~115 m|gokkusagi alabalik tkefal|Alanya'nın üstünde, soğuk.|Above Alanya, cold.|{DAM_TR}|{DAM_EN}
egirdir|lake|Eğirdir Gölü|Lake Eğirdir|=Eğirdir Gölü|~14 m|sudak sazan gumus havuz siraz|Sudağıyla ünlü, büyük tatlı su gölü.|A large freshwater lake famous for zander.|İçme suyu kaynağı: akaryakıtlı motor yasak bölgelere dikkat.|A source of drinking water: mind the zones without fuel engines.
beysehir|lake|Beyşehir Gölü|Lake Beyşehir|=Beyşehir Gölü|~9 m|sudak sazan kadife turna havuz gumus tkefal|Türkiye'nin en büyük tatlı su gölü.|The country's largest freshwater lake.|Bir bölümü millî parktır.|Partly a national park.
kovada|lake|Kovada Gölü|Lake Kovada|=Kovada Gölü|~7 m|sudak sazan havuz|Eğirdir'in sularını alır.|Receives water from Eğirdir.|Millî parktır.|A national park.
burdur|lake|Burdur Gölü|Lake Burdur|=Burdur Gölü|~60 m||Tuzlu ve sodalı; yalnızca küçük, korunan dişli sazancık yaşar.|Salty and alkaline; only a small protected killifish lives here.|Avlanacak balık yoktur.|Nothing to fish for.
salda|lake|Salda Gölü|Lake Salda|=Salda Gölü|~184 m||Türkiye'nin en derin göllerinden; suyu magnezyumlu.|One of the country's deepest lakes, rich in magnesium.|Avcılığa tamamen kapalıdır; özel çevre koruma bölgesidir.|Fully closed to fishing; a special protection area.
isikli|lake|Işıklı Gölü|Lake Işıklı|=Işıklı Gölü|~7 m|turna sazan kadife kizilkanat tkefal|Sazlıklı; turnasıyla bilinir.|Reedy; known for pike.|Yüzer adalara çıkarak avlanmak yasaktır.|Fishing from the floating islands is forbidden.
eber|lake|Eber Gölü|Lake Eber|=Eber Gölü|~3 m|turna sazan|Yüzen saz adaları.|Floating reed islands.||
porsuk|lake|Porsuk Barajı|Porsuk Reservoir|=Porsuk Baraj Gölü|~45 m|sazan turna tkefal havuz|Eskişehir–Kütahya arasında.|Between Eskişehir and Kütahya.|{DAM_TR}|{DAM_EN}
van|lake|Van Gölü|Lake Van|=Van Gölü|~450 m|incikefali|Sodalı; yalnızca inci kefali yaşar.|Soda lake; only the pearl mullet lives here.||
hazar|lake|Hazar Gölü|Lake Hazar|=Hazar Gölü|~205 m|siraz sazan biyikli|Elazığ'da derin göl.|A deep lake in Elazığ.||
cildir|lake|Çıldır Gölü|Lake Çıldır|=Çıldır Gölü|~42 m|sazan tkefal biyikli|Kışın buz altından avlanılır.|Fished through the ice in winter.||
keban|lake|Keban Barajı|Keban Reservoir|=Keban Baraj Gölü|~155 m|sazan biyikli siraz tkefal gokkusagi|Fırat üzerinde.|On the Euphrates.||
ataturk|lake|Atatürk Barajı|Atatürk Reservoir|=Atatürk Baraj Gölü|~160 m|sazan yayin biyikli siraz havuz|Türkiye'nin en büyük baraj gölü.|The country's largest reservoir.||
seyhan|lake|Seyhan Barajı|Seyhan Reservoir|=Seyhan Baraj Gölü|~45 m|sazan sudak yayin havuz tkefal|Adana kent merkezinde.|In the city of Adana.||
"""


# seas whose months the İzmir market corrects; the others take İstanbul's. Without numbers of their own the south's are the Aegean's
AEGEAN = ("ege", "akdeniz", "antalyak")
# the pelagic and trawled fish: hardly landed from mid-April to August, when the big boats must stay in port, whether there are any or not
SHUT = "lufer palamut istavrit hamsi sardalya kolyoz mezgit tekir barbunya bakalyaro kirlangic kalamar supya".split()
# trap nets on the Bosphorus shore caught bluefish all through April–June 2019 (11 and 30 % of the catch; İstanbul University thesis 61077)
SPRING = {"lufer": {"bogaz": {4: 4, 5: 5, 6: 4}}}


def corrected(i, own, at, market):
    """The guessed months (and the seas' own), each moved towards the market's numbers as far as those deserve."""
    e = market.get(i, {})
    def mix(months, seen, weight, skip=()):
        # the root: a tenth of the catch does not mean a tenth of the chance to find one
        v = [int(c) if m in skip else (1 - weight) * int(c) + weight * 9 * x ** .5 for m, (c, x) in enumerate(zip(months, seen))]
        top = max(map(int, months)) / max(v)
        return "".join(str(min(9, round(x * top))) for x in v)
    new, seas = own, dict(at)
    if "istanbul" in e and e["years"] >= .6:  # else the single years disagree too much
        w, skip = .6 * e["years"], range(4, 8) if i in SHUT else ()
        new = mix(own, e["istanbul"], w, skip)
        seas = {k: v if k in AEGEAN or k == "canakkale" else mix(v, e["istanbul"], w, skip) for k, v in seas.items()}
    if "izmir" in e:
        for k in AEGEAN:
            seas[k] = mix(at.get(k, at.get("ege", own)), e["izmir"], .5)
    elif new != own:
        for k in AEGEAN:
            seas.setdefault(k, own)
    for k, v in SPRING.get(i, {}).items():
        seas[k] = "".join(str(max(int(c), v.get(m + 1, 0))) for m, c in enumerate(seas[k]))
    return new, {k: v for k, v in seas.items() if v != new}


def best(months):
    """The longest run of months at least three quarters as good as the best: "9-12"."""
    v = [int(c) * 4 >= max(map(int, months)) * 3 for c in months]
    if sum(v) > 10:
        return "1-12"
    n, a = max((next(n for n in range(12) if not v[(a + n) % 12]), -a) for a in range(12))
    return f"{1 - a}-{(n - a - 1) % 12 + 1}"


def outline(lakes, want):
    """The biggest outline of this name, thinned to about 150 points."""
    name, _, near = want.partition("@")
    best = None
    for e in lakes:
        if e["tags"].get("name") != name or near and abs(e["bounds"]["minlat"] - float(near)) > 0.5:
            continue
        b = e["bounds"]
        size = (b["maxlat"] - b["minlat"]) * (b["maxlon"] - b["minlon"])
        if best is None or size > best[0]:
            best = size, e
    if not best:
        raise SystemExit("no outline for " + want)
    e = best[1]
    ways = [[(p["lon"], p["lat"]) for p in w["geometry"]] for w in ([e] if e["type"] == "way" else [m for m in e["members"] if m["role"] != "inner" and m.get("geometry")])]
    rings = []
    while ways:
        r = ways.pop(0)
        grew = True
        while r[0] != r[-1] and grew:
            grew = False
            for i, w in enumerate(ways):
                if w[0] == r[-1] or w[-1] == r[-1]:
                    r += (w if w[0] == r[-1] else w[::-1])[1:]
                    ways.pop(i)
                    grew = True
                    break
        rings.append(r)
    r = max(rings, key=lambda q: (max(p[0] for p in q) - min(p[0] for p in q)) * (max(p[1] for p in q) - min(p[1] for p in q)))
    step = 0.0003
    while len(t := thin(r, step)) > 150:
        step *= 1.3
    return t


def middle(ring):
    """A point well inside: the middle of the widest stretch of water on a few parallels."""
    ys, best = [p[1] for p in ring], (0, 0, 0)
    for k in range(3, 8):
        y = min(ys) + (max(ys) - min(ys)) * k / 10
        xs = sorted(a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) for a, b in zip(ring, ring[1:] + ring[:1]) if (a[1] > y) != (b[1] > y))
        for a, b in zip(xs[::2], xs[1::2]):
            best = max(best, (b - a, y, (a + b) / 2))
    return round(best[1], 4), round(best[2], 4)


def thin(p, tol):
    keep, k = [False] * len(p), cos(radians(p[0][1]))
    keep[0] = keep[-1] = True
    far = max(range(len(p)), key=lambda i: hypot((p[i][0] - p[0][0]) * k, p[i][1] - p[0][1]))
    keep[far] = True
    todo = [(0, far), (far, len(p) - 1)]
    while todo:
        a, b = todo.pop()
        (x0, y0), (x1, y1) = p[a], p[b]
        dx, dy = (x1 - x0) * k, y1 - y0
        n, best, at = hypot(dx, dy) or 1e-12, tol, None
        for i in range(a + 1, b):
            d = abs((p[i][0] - x0) * k * dy - (p[i][1] - y0) * dx) / n
            if d > best:
                best, at = d, i
        if at:
            keep[at] = True
            todo += [(a, at), (at, b)]
    return [q for q, y in zip(p, keep) if y]


def rows(s):
    return [l.split("|") for l in s.strip().splitlines()]


def main():
    lakes = [e for f in sys.argv[1:] for e in json.loads(Path(f).read_text())["elements"] if "bounds" in e]
    out = Path(__file__).resolve().parent.parent / "fishing.json"
    old = {} if lakes else {w["id"]: w for w in json.loads(out.read_text(encoding="utf-8"))["waters"]}
    active = {r[0]: r[1:] for r in rows(ACTIVE)}
    when = dict(x.split(":") for x in WHEN.split())
    how = {r[0]: r[1:] for r in rows(HOW)}
    notes = {r[0]: r[1:] for r in rows((Path(__file__).parent / "fish_notes.txt").read_text(encoding="utf-8"))}
    market = json.loads((Path(__file__).parent / "market.json").read_text())
    fish = {}
    for i, tr, en, la, sea, size, most, closed, good, deep in rows(FISH):
        bt, be, gt, ge, ht, he = how.pop(i)
        own, at = active[i][0], dict(x.split(":") for x in active.pop(i)[1:])
        months, seas = corrected(i, own, at, market) if i in market else (own, at)
        if months != own:
            best_ = best(months)
        else:
            best_ = good
        if months != own or best_ != good:
            print(f"  {i}: {own} → {months}, {good} → {best_}", seas.get("ege", ""))
        e = market.get(i, {})
        fish[i] = {"tr": tr, "en": en, "la": la, "sea": sea == "s", "size": size, "most": most, "closed": closed, "best": best_, "deep": deep,
                   "bait": [be, bt], "gear": [ge, gt], "how": [he, ht],
                   **{k: [e, t] for k, t, e in zip(("life", "why", "tips"), notes[i][::2], notes.pop(i)[1::2])},
                   "months": months, "months_at": seas, "bottom": sea == "s" and i not in PELAGIC.split(), "when": when[i]}
        if e.get("swing", 0) >= 8 and e["tonnes"] > 300:  # the catch, not only the fishing, changes from year to year
            fish[i]["swing"] = round(e["swing"])
    assert not how and not active and not notes, (how.keys(), active.keys(), notes.keys())
    wiki = fish_links.weave(fish)
    waters = []
    for i, kind, tr, en, at, box, names, at_, ae, rt, re in ([*r[:5], *r[5:]] for r in rows(WATER)):
        w = {"id": i, "kind": kind, "tr": tr, "en": en, "fish": names.split(), "about": [ae, at_], "rules": [re, rt]}
        assert all(f in fish for f in w["fish"]), (i, names)
        if kind == "lake":
            if lakes:
                ring = outline(lakes, at[1:])
                w["ring"] = [round(c, 4) for p in ring for c in p]
            else:
                w["ring"] = old[i]["ring"]
                ring = list(zip(w["ring"][::2], w["ring"][1::2]))
            xs, ys = w["ring"][::2], w["ring"][1::2]
            w["lat"], w["lon"] = middle(ring)
            w["deep"] = box
        else:
            w["lat"], w["lon"] = map(float, at.split(","))
            if box:
                w["box"] = [float(x) for x in box.split(",")]
        waters.append(w)
    out.write_text(json.dumps({"fish": fish, "waters": waters, "wiki": wiki}, ensure_ascii=False, separators=(",", ":")))
    print(out, len(fish), "fish", len(waters), "waters", len(wiki), "articles", out.stat().st_size // 1024, "KB")


main()
