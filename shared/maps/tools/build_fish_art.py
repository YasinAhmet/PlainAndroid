#!/usr/bin/env python3
"""Draws every fish of the guide into shared/maps/fish/<id>.webp, and writes what to look at (fish/looks.json).

  build_fish_art.py [ID…]

The pictures are drawn here from the species' proportions, colours and marks (fish_species.py, by fishdraw.py): no photo or other
picture is used, and nothing is flat: artkit.py works out how light falls on scales, bones, fins and wet skin. All are to one standard: from the side, the same length, the same light, facing left. Only sole and flounder face
right, because both their eyes lie on that side. Needs python3-cairo, python3-numpy and python3-pil. About half a minute each;
ART_SS=1 draws quick drafts, ART_JOBS sets how many are drawn at once."""
from multiprocessing import Pool
from pathlib import Path
import json
import os
import sys

import fish_species as species
from fishdraw import H, W, place

OUT = Path(__file__).resolve().parent.parent / "fish"
FLAT = ("kalkan", "dil", "pisi")

# id | usual cm | largest cm | marks on the picture: u,v,TR,EN; … (fishdraw.place) | mixed up with, TR | EN
NOTES = """
lufer|15–40|100|.07,.3,Alt çene hafif önde ve kesici dişler sivri,Lower jaw juts out with sharp cutting teeth;.4,-1.04,Alçak ve dikenli ilk sırt yüzgeci,Low spiny first dorsal fin;.3,.1,Göğüs yüzgeci dibinde koyu leke,Dark blotch at the base of the pectoral fin|Boyuna göre adı değişir: defne yaprağı, çinekop, sarıkanat, lüfer, kofana.|Its Turkish name changes with its size: çinekop, sarıkanat, lüfer, kofana.
palamut|30–50|85|.5,-.6,Sırtta eğik koyu çizgiler,Slanting dark lines on the back;.85,-1.02,Kuyruğa kadar küçük yüzgeççikler,Row of finlets down to the tail;.07,.3,Büyük ağız ve belirgin dişler,Large mouth with clear teeth|Yazılı orkinosun karnında benekler vardır ve çizgileri dalgalıdır. 60 cm üstüne torik denir.|Little tunny has spots under the pectoral fin and wavy lines. Over 60 cm it is called torik.
istavrit|12–25|50|.75,.02,Yan çizgi boyunca sert pullar (dikenli çizgi),Hard scutes along the lateral line;.265,-.32,Solungaç kapağında siyah nokta,Black spot on the gill cover;.1,-.18,İri göz,Large eye|Uskumru ve kolyozda yan çizgi pulları yoktur, sırt dalgalı desenlidir.|Mackerels have no scutes and a wavy pattern on the back.
levrek|30–60|100|.45,-1.07,Birbirinden ayrı iki sırt yüzgeci,Two separate dorsal fins;.28,-.2,Solungaç kapağında koyu leke ve iki diken,Dark patch and two spines on the gill cover;.65,.1,Gümüşi ve lekesiz yan (yavruları benekli olabilir),Plain silvery flank (young may be spotted)|Benekli levrek (ayrı bir tür) erişkinken de siyah beneklidir. Sarıağızın ağız içi sarıdır.|Spotted sea bass keeps black spots as an adult. Meagre is yellow inside the mouth.
cipura|20–40|70|.105,-.63,Gözler arasında altın sarısı bant,Golden band between the eyes;.285,-.35,Solungaç kapağı üstünde koyu leke,Dark blotch at the top of the gill cover;.05,.35,Alçak ağız ve ezici güçlü dişler,Low mouth with strong crushing teeth|Mercan pembedir; karagöz ve sargozda siyah bant ya da leke vardır.|Pandora is pink; two-banded and white bream carry black bars.
karagoz|15–25|45|.255,-.6,Ensede siyah bant,Black band on the nape;.9,0,Kuyruk sapını saran ikinci siyah bant,Second black band round the root of the tail;.55,-.2,İnce altın sarısı çizgiler,Thin golden lines|Sargozda ense bandı yoktur, gövdede dik ince çizgiler vardır.|White bream has no nape band but thin upright bars.
sargoz|18–30|45|.49,-.4,Gövdede 8–9 dik ince çizgi,8–9 thin upright bars;.9,-.5,Kuyruk sapında siyah eyer leke,Black saddle at the root of the tail;1.2,.55,Kuyruk yüzgecinin arka kenarı siyah,Black rear edge of the tail fin|Karagözde yalnızca iki kalın bant bulunur. Mırmırın burnu daha sivridir.|Two-banded bream has just two broad bands. Striped bream has a longer snout.
mercan|15–30|60|.5,-.5,Pembe sırtta küçük mavi benekler,Small blue dots on a pink back;.27,-.1,Solungaç kapağı kenarı koyu kırmızı,Dark red edge of the gill cover;.135,-.3,Göz burun boyundan küçük,Eye smaller than the snout is long|Fangri mercanın kuyruk uçları beyaz, başı daha diktir. Sinagrit çok daha iri ve köpek dişlidir.|Red porgy has white tail tips and a steeper head. Dentex is far bigger, with canine teeth.
mirmir|20–30|55|.6,-.4,Gövdede 12–14 ince dik çizgi,12–14 thin upright bars;.06,.1,Uzun ve sivri burun,Long pointed snout;.05,.42,Aşağı bakan etli ağız,Low fleshy mouth|Sargozun gövdesi yüksektir, kuyruk sapında siyah leke vardır.|White bream is deeper and has a black saddle at the tail.
melanur|15–25|35|.93,-.1,Kuyruk sapında beyaz halkalı siyah leke,White-ringed black spot at the root of the tail;.12,-.2,İri göz,Large eye;.55,-.3,Boyuna ince koyu çizgiler,Fine dark lines lengthwise|Kupesin gövdesi daha incedir ve kuyruk lekesi yoktur.|Bogue is slimmer and lacks the tail spot.
barbunya|10–18|30|.05,-.35,Dik inen kısa alın,Steep short forehead;.13,1.05,Çenede iki uzun bıyık,Two long barbels on the chin;.4,-1.09,İlk sırt yüzgeci desensiz,Plain first dorsal fin|Tekirin alnı daha yatıktır; gövdesi sarı–kırmızı çizgili, ilk sırt yüzgeci desenlidir.|Striped red mullet has a gentler forehead, yellow and red stripes and a marked first dorsal fin.
tekir|12–25|40|.55,-.3,Boyuna kırmızı ve sarı çizgiler,Red and yellow stripes lengthwise;.4,-1.09,İlk sırt yüzgecinde koyu desen,Dark pattern on the first dorsal fin;.13,1.05,Çenede iki uzun bıyık,Two long barbels on the chin|Barbunyanın alnı dik, ilk sırt yüzgeci desensizdir.|Red mullet has a steep forehead and a plain first dorsal fin.
mezgit|12–25|70|.58,-1.06,Üç sırt yüzgeci,Three dorsal fins;.6,1.05,İki anüs yüzgeci,Two anal fins;.28,-.05,Göğüs yüzgeci dibinde siyah leke,Black spot at the base of the pectoral fin|Bakalyaronun iki sırt yüzgeci vardır, ağzının içi siyahtır.|Hake has two dorsal fins and a black mouth lining.
bakalyaro|20–45|120|.7,-1.04,Uzun ve ortası çentikli ikinci sırt yüzgeci,Long second dorsal fin with a dip;.08,.25,Büyük ağız ve iğne gibi dişler,Large mouth with needle teeth;.34,-1.07,Kısa ve üçgen ilk sırt yüzgeci,Short triangular first dorsal fin|Mezgitin üç sırt yüzgeci vardır ve ağzı küçüktür.|Whiting has three dorsal fins and a smaller mouth.
kefal|25–50|90|.05,-.6,Geniş ve üstten basık baş,Broad head flattened on top;.6,-.1,Boyuna koyu çizgiler ve iri pullar,Dark lines lengthwise and large scales;.49,-1.06,Dört dikenli küçük ilk sırt yüzgeci,Small first dorsal fin with four spines|Levreğin ağzı çok daha büyüktür. Has kefalde gözü saydam bir kapak örter.|Sea bass has a much larger mouth. The flathead mullet has clear eyelids.
zargana|30–60|90|.1,0,İki çenesi de uzun gaga,Beak of two long jaws;.84,-1.03,Kuyruğa yakın sırt ve anüs yüzgeçleri,Dorsal and anal fins close to the tail;.6,-.1,İnce uzun gövde (kılçıkları yeşildir),Thin long body (its bones are green)|Zurnanın çeneleri kısadır ve kuyruk önünde yüzgeççikleri vardır.|The saury has shorter jaws and finlets before the tail.
sardalya|10–18|25|.55,-.25,Yanda soluk koyu benek dizisi,Faint row of dark spots on the flank;.21,.5,Solungaç kapağında ışınsal çizgiler,Radiating lines on the gill cover;.6,.6,İri ve kolay dökülen pullar,Large scales that fall off easily|Hamsinin ağzı gözün çok arkasına uzanır, gövdesi daha incedir.|Anchovy has a mouth reaching far behind the eye and a slimmer body.
hamsi|8–14|20|.13,.45,Gözün arkasına uzanan büyük ağız,Large mouth reaching behind the eye;.01,-.3,Öne taşan sivri burun,Pointed snout that juts forward;.6,-.05,Yanda parlak gümüş bant,Bright silver band on the flank|Sardalyanın ağzı küçük, gövdesi daha yüksektir.|Sardine has a small mouth and a deeper body.
kolyoz|18–30|55|.55,.4,Karın yanında gri benekler,Grey spots on the lower flank;.09,-.12,İri göz,Large eye;.5,-.6,Sırtta ince ve sık dalgalı çizgiler,Fine crowded wavy lines on the back|Uskumrunun karnı lekesizdir, sırt çizgileri kalındır.|Atlantic mackerel has a plain belly and bolder lines.
uskumru|20–35|60|.5,-.6,Sırtta kalın dalgalı çizgiler,Bold wavy lines on the back;.55,.4,Beneksiz beyaz karın,Plain white belly;.88,-1.02,Kuyruk önünde beşer yüzgeççik,Five finlets above and below before the tail|Kolyozun gözü daha iridir ve karnı beneklidir.|Chub mackerel has a larger eye and a spotted belly.
kalkan|40–70|100|.55,.5,Pul yerine kemiksi düğmeler,Bony knobs instead of scales;.13,-.15,İki göz de sol yanda,Both eyes on the left side;.6,-1.08,Neredeyse yuvarlak gövde,Almost round body|Pisi ve dilin gözleri sağ yandadır, gövdeleri daha uzundur.|Flounder and sole have their eyes on the right and longer bodies.
dil|20–35|60|.6,.0,Dil biçiminde uzun oval gövde,Long tongue-shaped body;.245,.08,Göğüs yüzgecinin ucunda siyah leke,Black spot at the tip of the pectoral fin;.09,-.2,Gözleri küçük ve sağ yanda,Small eyes on the right side|Pisinin gövdesi daha geniş, kuyruğu ayrıktır.|Flounder is wider and its tail stands apart from the fins.
pisi|15–30|50|.1,-.2,İki göz de sağ yanda,Both eyes on the right side;.5,-.4,Turuncuya çalan lekeler (soluk olabilir),Orange-tinged spots (may be faint);1.12,0,Ayrı ve düz kesik kuyruk,Separate tail with a straight edge|Kalkanın gözleri solda, derisi düğmelidir.|Turbot has its eyes on the left and knobs on the skin.
kirlangic|20–40|75|.42,.6,Mavi kenarlı çok büyük göğüs yüzgeçleri,Very large pectoral fins edged in blue;.31,1.08,"Yürüyen" üç serbest ışın,Three free rays it walks on;.08,0,Kemikli ve eğimli baş,Bony sloping head|Öbür kırlangıç türlerinde göğüs yüzgeci daha küçük ve soluktur.|Other gurnards have smaller, paler pectoral fins.
iskorpit|12–20|35|.45,-1.1,Zehirli sırt dikenleri: dokunmayın,Venomous dorsal spines: do not touch;.125,-1.05,Gözün üstünde deri uzantısı,Skin flap above the eye;.5,0,Kahverengi alacalı gövde,Mottled brown body|Lipsöz kırmızıdır, çenesinin altında deri saçakları vardır.|Red scorpionfish is red with skin flaps under the chin.
lipsoz|20–35|50|.45,-1.1,Zehirli sırt dikenleri: dokunmayın,Venomous dorsal spines: do not touch;.1,1.03,Çene altında deri saçakları,Skin flaps under the chin;.55,-1.07,Sırt yüzgecinde koyu leke,Dark spot on the dorsal fin|İskorpit daha küçük ve kahverengidir, çene saçağı yoktur.|Black scorpionfish is smaller, brown and has no chin flaps.
eskina|25–45|70|.35,1.1,Beyaz kenarlı siyah karın yüzgeçleri,Black pelvic fins with a white front edge;.35,-.9,Kambur sırt,Humped back;.05,.5,Aşağı bakan ağız,Mouth facing down|Minekopta eğik sarı çizgiler ve çenede kısa bıyık vardır.|Shi drum has slanting yellow lines and a short chin barbel.
minekop|30–60|100|.55,0,Eğik ve dalgalı altın sarısı çizgiler,Slanting wavy golden lines;.047,1.02,Çenede kısa ve kalın bıyık,Short thick barbel on the chin;.285,0,Solungaç kapağının arka kenarı siyah,Black rear edge of the gill cover|Eşkina koyu bronzdur, bıyığı yoktur.|Brown meagre is dark bronze and has no barbel.
izmarit|10–18|25|.5,-.08,Gövde ortasında koyu leke,Dark blotch mid-body;.55,-1.06,Tek ve uzun sırt yüzgeci,Single long dorsal fin;.65,.2,Boyuna mavimsi çizgiler,Bluish lines lengthwise|Kupes daha incedir, altın sarısı çizgilidir, lekesi yoktur.|Bogue is slimmer with golden lines and no blotch.
kupes|15–25|35|.6,-.1,Boyuna 3–5 altın sarısı çizgi,3–5 golden lines lengthwise;.09,-.12,İri göz,Large eye;.05,.2,Çok küçük ağız,Very small mouth|Melanurun kuyruk sapında siyah leke vardır.|Saddled bream has a black spot at the tail root.
sinarit|35–60|100|.07,.35,Öne çıkan köpek dişleri,Protruding canine teeth;.5,-.6,Mavi benekli mavimsi–pembe sırt,Blue-pink back with blue dots;.12,-.7,Güçlü ve eğimli alın,Strong sloping forehead|Mercan küçüktür ve köpek dişi yoktur.|Pandora is small and has no canines.
akya|40–90|200|.45,0,Dalgalı koyu yan çizgi,Wavy dark lateral line;.5,-1.12,Sivri uzayan sırt yüzgeci,Pointed dorsal fin lobe;.52,1.12,Aynı biçimde anüs yüzgeci,Matching anal fin lobe|Sarıkuyrukta gözden geçen koyu bant ve yanda sarı şerit vardır.|Amberjack has a dark band through the eye and a yellow stripe.
sarikuyruk|40–100|190|.16,-.55,Gözden enseye çıkan koyu bant,Dark band from the eye to the nape;.6,-.15,Yanda amber sarısı şerit,Amber stripe on the flank;1.12,.38,Sarımsı çatal kuyruk,Yellowish forked tail|Akyanın yan çizgisi dalgalıdır, sarı şeridi yoktur.|Leerfish has a wavy lateral line and no yellow stripe.
lambuka|50–100|200|.3,-1.09,Baştan kuyruğa tek sırt yüzgeci,One dorsal fin from head to tail;.03,-.5,Dik alın (erkekte daha belirgin),Steep forehead (stronger in males);.55,.2,Yeşil–sarı gövdede mavi benekler,Blue dots on a green and gold body|Benzeri yoktur; öldükten sonra rengi hızla solar.|Unlike any other; its colours fade quickly after death.
yaziliorkinos|45–80|120|.7,-.6,Sırtın arka yarısında dalgalı çizgiler,Wavy lines on the rear half of the back;.36,.5,Göğüs yüzgeci altında koyu benekler,Dark spots below the pectoral fin;.33,-1.06,Öne doğru yükselen ilk sırt yüzgeci,First dorsal fin tall in front|Palamutun çizgileri düz ve eğiktir, karnında benek yoktur.|Bonito has straight slanting lines and no belly spots.
lagos|40–80|120|.22,.12,Yanakta üç açık renk çizgi,Three pale lines on the cheek;1.18,.0,Yuvarlak ve açık kenarlı kuyruk,Rounded tail with a pale edge;.56,-.3,Silik dik koyu bantlar,Faint dark upright bands|Orfoz koyu kahverengidir, açık lekelidir ve avı yasaktır.|Dusky grouper is dark brown with pale blotches, and protected.
orfoz|50–90|150|.55,-.4,Koyu kahve gövdede açık lekeler,Pale blotches on a dark brown body;1.18,0,Beyaz kenarlı yuvarlak kuyruk,Rounded tail with a white edge;.45,-1.08,Turuncu kenarlı sırt yüzgeci,Dorsal fin edged in orange|Lagosun yanağında açık çizgiler vardır. Orfoz yakalanırsa hemen bırakın.|White grouper has pale cheek lines. Release a dusky grouper at once.
iskarmoz|30–60|165|.06,.2,Sivri dişli uzun çeneler,Long jaws with fang-like teeth;.6,-.5,Sırttan inen koyu çizgiler,Dark bars from the back;.6,-1.05,Birbirinden çok uzak iki sırt yüzgeci,Two dorsal fins far apart|Zargananın çeneleri gaga gibi uzundur, tek sırt yüzgeci vardır.|Garfish has a true beak and one dorsal fin.
kalamar|15–25|40|@0,Gövdenin yarısını geçen baklava biçimli yüzgeç,Diamond-shaped fins longer than half the body;@1,İki uzun yakalama kolu,Two long feeding tentacles;@2,İri yuvarlak göz,Large round eye|Sübyenin gövdesi geniş, yüzgeci bütün kenarı dolaşır. Boylar gövde içindir.|Cuttlefish is broad with a fin all round. Lengths are of the body only.
supya|12–25|45|@0,Sırtta zebra gibi çizgiler,Zebra-like bands on the back;@1,W biçiminde göz bebeği,W-shaped pupil;@2,Gövdeyi çevreleyen ince yüzgeç,Narrow fin all round the body|Kalamar incedir ve yüzgeci yalnızca arka yarıdadır. İçinde sert sübye kemiği vardır.|Squid is slim with fins at the rear only. A cuttlebone lies inside.
ahtapot|40–80|150|@0,Torba biçiminde gövde,Bag-shaped body;@1,Yatay çizgi biçiminde göz bebeği,Pupil shaped like a level bar;@2,Sekiz kol ve ikişer sıra vantuz,Eight arms with two rows of suckers|Misk ahtapotunun kollarında tek sıra vantuz bulunur. Boylar kollarla birliktedir.|Musky octopus has a single row of suckers. Lengths include the arms.
sariagiz|40–90|200|.07,.35,Ağız içi sarı–turuncu,Yellow-orange inside the mouth;.6,-.12,Yan çizgi boyunca açık benekler,Pale spots along the lateral line;1.17,0,Düz ya da hafif çıkık kuyruk,Straight or slightly rounded tail|Levreğin kuyruğu çatallıdır, sırt yüzgeçleri ayrıdır.|Sea bass has a forked tail and separate dorsal fins.
trakonya|15–30|50|.29,-1.07,Zehirli siyah ilk sırt yüzgeci,Venomous black first dorsal fin;.26,-.46,Solungaç kapağında zehirli diken,Venomous spine on the gill cover;.08,-.95,Başın üstünde duran gözler,Eyes on top of the head|Kuma gömülür: çıplak ayakla basmayın, elle tutmayın.|Buries itself in sand: do not step on it barefoot or hold it.
balon|20–60|110|.02,.0,Gaga gibi dört diş,Four teeth like a beak;.6,.0,Yanda gümüş bant,Silver band on the flank;.5,-.7,Sırtta koyu benekler,Dark spots on the back|Zehirlidir: kesinlikle yemeyin; pişirmek zehri yok etmez. Güçlü çenesine dikkat edin.|Poisonous: never eat it; cooking does not destroy the poison. Mind its strong bite.
aslan|15–30|45|.4,-1.3,Uzun ve zehirli sırt dikenleri,Long venomous dorsal spines;.6,.8,Yelpaze gibi göğüs yüzgeçleri,Fan-like pectoral fins;.13,.1,Kırmızı–beyaz çizgiler,Red and white bands|İskorpitten uzun dikenleri ve yelpaze yüzgeçleriyle ayrılır. Dikenleri kesilince eti yenir.|Told from scorpionfish by its long spines and fans. Edible once the spines are cut off.
sazan|30–60|120|.05,1.0,Ağzın iki yanında ikişer bıyık,Two barbels on each side of the mouth;.6,-1.06,Uzun sırt yüzgeci,Long dorsal fin;.5,.0,İri pullar (aynalı sazanda az sayıda),Large scales (few on mirror carp)|Havuz balığının bıyığı yoktur, gövdesi daha yüksektir.|Prussian carp has no barbels and a deeper body.
havuz|15–25|45|.03,.15,Küçük ve bıyıksız ağız,Small mouth without barbels;.5,-.8,Yüksek ve yassı gövde,Deep flat body;.6,-1.08,Uzun sırt yüzgeci,Long dorsal fin|Sazanın dört bıyığı vardır.|Common carp has four barbels.
turna|40–80|130|.07,.0,Ördek gagası gibi yassı uzun ağız,Long flat duck-bill snout;.81,-1.07,Kuyruğa yakın tek sırt yüzgeci,Single dorsal fin close to the tail;.55,0,Yeşil gövdede açık benekler,Pale spots on a green body|Sudakın iki sırt yüzgeci vardır. Dişlerine dikkat edin.|Zander has two dorsal fins. Mind the teeth.
sudak|30–60|100|.07,.25,Öne çıkan köpek dişleri,Protruding canine teeth;.7,-1.06,Benek sıralı iki sırt yüzgeci,Two dorsal fins with rows of dots;.105,-.3,Karanlıkta parlayan donuk göz,Glassy eye that shines in the dark|Tatlısu levreğinin alt yüzgeçleri kırmızıdır, gövdesi yüksektir.|Perch has red lower fins and a deeper body.
tlevrek|12–25|50|.54,-.3,5–8 koyu dik bant,5–8 dark upright bands;.56,-1.04,İlk sırt yüzgecinin arkasında siyah leke,Black spot at the rear of the first dorsal fin;.7,1.05,Kırmızı–turuncu alt yüzgeçler,Red-orange lower fins|Sudak daha uzun ve ince, yüzgeçleri soluktur.|Zander is longer and slimmer with pale fins.
yayin|80–150|300|.3,.25,Üst çenede iki çok uzun bıyık,Two very long barbels on the upper jaw;.72,1.04,Kuyruğa kadar uzanan anüs yüzgeci,Anal fin that runs to the tail;.6,-.3,Pulsuz ve kaygan deri,Slippery skin without scales|Yılan balığının bıyığı yoktur.|Eel has no barbels.
kadife|20–40|70|.095,-.25,Kırmızımsı küçük göz,Small reddish eye;.045,.45,Ağız köşesinde birer küçük bıyık,One small barbel at each corner of the mouth;.6,.0,Çok küçük pullar ve kalın sümüksü deri,Tiny scales under thick slime|Sazanın pulları iri, sırt yüzgeci uzundur.|Carp has large scales and a long dorsal fin.
kizilkanat|15–25|45|.02,-.3,Yukarı bakan ağız,Mouth facing up;.77,1.06,Parlak kırmızı alt yüzgeçler,Bright red lower fins;.61,-1.08,Karın yüzgecinin gerisinde başlayan sırt yüzgeci,Dorsal fin set behind the pelvic fins|Kızılgözün ağzı öne bakar, gözü kırmızıdır.|Roach has a forward mouth and a red eye.
tkefal|20–40|70|.06,.2,Geniş ağız ve kalın baş,Wide mouth and thick head;.5,-.2,Koyu kenarlı iri pullar,Large scales with dark edges;.73,1.06,Dışa yuvarlak anüs yüzgeci,Anal fin with a rounded edge|Kızılkanadın gövdesi yüksek, ağzı yukarı bakar.|Rudd is deeper with an upturned mouth.
siraz|20–40|60|.03,.95,Altta ve enine keskin dudaklı ağız,Mouth underneath with a sharp wide edge;.06,1.03,Bir çift kısa bıyık,One pair of short barbels;.5,-.6,Küçük pullar ve ince koyu benekler,Small scales and fine dark spots|Bıyıklı balığın iki çift bıyığı ve etli dudakları vardır.|Barbel has two pairs of barbels and fleshy lips.
biyikli|20–50|100|.045,1.05,İki çift bıyık,Two pairs of barbels;.03,.7,Uzun burun ve etli dudaklar,Long snout and fleshy lips;.51,-1.08,Kısa ve yüksek sırt yüzgeci,Short tall dorsal fin|Sazanın sırt yüzgeci çok daha uzundur.|Carp has a much longer dorsal fin.
gokkusagi|25–40|80|.6,-.02,Boydan boya pembe bant,Pink band from head to tail;1.12,.3,Benekli kuyruk yüzgeci,Spotted tail fin;.8,-1.03,Küçük yağ yüzgeci,Small adipose fin|Doğal alabalığın kırmızı benekleri vardır, kuyruğu beneksizdir.|Brown trout has red spots and a plain tail.
alabalik|15–30|80|.6,-.1,Açık halkalı kırmızı ve siyah benekler,Red and black spots in pale rings;1.12,0,Beneksiz kuyruk yüzgeci,Plain tail fin;.8,-1.03,Kenarı kırmızımsı yağ yüzgeci,Adipose fin tinged red|Gökkuşağı alabalığında pembe bant ve benekli kuyruk vardır.|Rainbow trout has a pink band and a spotted tail.
gumus|5–9|14|.6,-.1,Yanda parlak gümüş şerit,Bright silver stripe on the flank;.085,-.1,Başa göre çok iri göz,Very large eye for the head;.5,-1.04,İki küçük sırt yüzgeci,Two small dorsal fins|İnci kefali yavrusunun tek sırt yüzgeci vardır.|Young cyprinids have a single dorsal fin.
incikefali|15–22|30|.03,-.1,Hafif yukarı bakan küçük ağız,Small mouth tilted up;.55,.1,İnci gibi gümüşi yan,Pearly silver flank;.57,-1.06,Tek ve kısa sırt yüzgeci,Single short dorsal fin|Van Gölü'nde bu boyda başka balık yaşamaz.|No other fish of this size lives in Lake Van.
yilan|40–80|130|.65,-1.02,Sırt–kuyruk–anüs yüzgeçleri birleşik,Dorsal–tail–anal fins joined in one;.137,0,Karın yüzgeci yok (yalnız göğüs yüzgeci var),No pelvic fins (only pectoral fins);.02,.1,Öne çıkan alt çene,Lower jaw juts out|Müren göğüs yüzgeçsizdir. Yılan balığı yakalanırsa hemen bırakın.|Moray has no pectoral fins. Release an eel at once.
"""


def make(line):
    i, usual, most, marks, tr, en = line.split("|")
    f = getattr(species, i)()
    im = f.draw(flat=True, shine=.12) if i in FLAT else f.draw()
    box = im.getchannel("A").getbbox()
    assert box[0] > 3 and box[1] > 3 and box[2] < W - 3 and box[3] < H - 3, (i, box)
    im.save(OUT / f"{i}.webp", quality=80, alpha_quality=88, method=6)
    out = []
    for m in marks.split(";"):
        p = m.split(",")
        x, y = f.marks[int(p[0][1:])] if p[0][0] == "@" else place(f, float(p[0]), float(p[1]))
        assert 0 < x < 1 and 0 < y < 1, (i, m)
        out.append([x, y, p[-1], p[-2]])
    return i, {"usual": usual, "most": most, "marks": out, "note": [en, tr]}


def main():
    OUT.mkdir(exist_ok=True)
    lines = NOTES.strip().splitlines()
    with Pool(int(os.environ.get("ART_JOBS", 0)) or None) as p:
        looks = dict(p.imap(make, [l for l in lines if not sys.argv[1:] or l.split("|")[0] in sys.argv[1:]]))
    f = OUT / "looks.json"
    if sys.argv[1:]:
        looks = json.loads(f.read_text(encoding="utf-8")) | looks
    f.write_text(json.dumps(looks, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(len(looks), "fish", sum(q.stat().st_size for q in OUT.iterdir()) // 1024, "KB")


if __name__ == "__main__":
    main()
