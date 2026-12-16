"""Surveille des sites de concours et envoie les nouveautés sur Discord."""
import zoneinfo
import datetime, functools, html, json, os, re, sys, time, unicodedata, urllib.parse, urllib.request, urllib.robotparser
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

# Mots à repérer (sans accents, en minuscules). Ajoute ou retire ce que tu veux.
MOTS = [
        "facebook",
        # voyages et séjours
        "billet d avion", "billets d avion", "croisiere", "camping", "hotel", "week end", "weekend",
        "sejour linguistique", "angleterre", "londres",
        # sorties, salons, TCG
        "cinema", "concert", "concerts", "festival", "japan expo", "tcg", "cartes a collectionner",
        "booster", "display",
        # près de chez toi et fêtes
        "boulogne billancourt", "galette", "saint valentin", "paques",
        "avent", "dofus", "league of legends", "lol", "jeu video", "jeux video", "gaming", "gamer",
        "ps5", "playstation", "xbox", "nintendo", "switch", "pc portable", "console",
        "smartphone", "iphone", "casque", "ecouteurs", "enceinte", "tablette", "ecran",
        "pokemon", "riftbound", "one piece", "valorant", "etb",
        "voyage", "voyages", "sejour", "fantasy", "mangas",
        "tv", "clavier", "souris", "high tech", "drone", "livre", "livres", "roman", "manga", "bd"]

# Pages lues : (adresse, forme des liens de concours, tout garder ?).
# "True" : la page est déjà classée par thème, pas besoin de filtrer par mots.
PAGES = [
    ("https://www.ledemondujeu.com/concours-facebook-1.html", r"-jusqu-au-.+\.php$", True),
    ("https://www.lepiratedujeu.com/", r"/concours/", False),
    ("https://bonsplansmania.fr/categorie/concours", r"/article/", False),
    ("https://www.concours-du-net.com/concours-high-tech-multimedia",
     r"/jeu-concours-.+-[0-9a-f]{16}$", True),
    ("https://www.ledemondujeu.com/concours-gagner-high-tech-1.html",
     r"-jusqu-au-.+\.php$", True),
    ("https://www.ledemondujeu.com/concours-gagner-livres-bd-1.html",
     r"-jusqu-au-.+\.php$", True),
    ("https://www.ledemondujeu.com/concours-gagner-voyages-1.html", r"-jusqu-au-.+\.php$", True),
    ("https://www.concours-du-net.com/concours-par-cadeaux-voyage-sejour.html",
     r"/jeu-concours-.+-[0-9a-f]{16}$", True),
    ("https://www.ledemondujeu.com/concours-pour-gagner-manga.html", r"-jusqu-au-.+\.php$", True),
    ("https://www.pika.fr/jeu/", r"/jeu/concours-", True),
]
# Suivi d'organisateurs : leurs pages sur les sites de concours (pas X ni Insta en direct).
# Format : (nom du compte, adresse de la page, forme des liens de concours).
COMPTES = [
    ("poketeamfr", "https://www.lepiratedujeu.com/organisateur/poketeamfr-1.html", r"/concours/"),
    ("pokecardex_fr", "https://www.lepiratedujeu.com/organisateur/pokecardexfr-1.html", r"/concours/"),
    ("destocktcg", "https://www.ledemondujeu.com/jeux-concours-destocktcg.fr.html", r"-jusqu-au-.+\.php$"),
    ("Micromania", "https://www.ledemondujeu.com/concours-pour-gagner-micromania.html", r"-jusqu-au-.+\.php$"),
]

# Recherches d'actualités (flux RSS), utiles pour les thèmes rares.
# (recherche Google Actualités, mots dont l'un au moins doit être dans le titre)
RECHERCHES = [
    ("concours calendrier de l'Avent", ["avent"]),
    ("concours Dofus", ["dofus"]),
    ('concours "League of Legends"', ["league of legends"]),
    ("concours gagner billets d'avion", ["avion", "vol", "vols", "billets"]),
    ("concours compagnie aérienne à gagner", ["avion", "vol", "vols", "billets"]),
    ("concours aéroport à gagner", ["aeroport"]),
    ("concours gagner séjour", ["sejour", "voyage", "week end"]),
    ("concours séjour linguistique Angleterre", ["linguistique", "angleterre", "londres"]),
    ("concours Boulogne-Billancourt à gagner", ["boulogne billancourt"]),
    ("concours gagner places de concert", ["concert", "concerts", "festival"]),
    ("concours gagner places de cinéma", ["cinema"]),
    ("concours Japan Expo à gagner", ["japan expo"]),
    ("concours Pokémon cartes à gagner", ["pokemon"]),
    ("concours One Piece cartes à gagner", ["one piece"]),
    ("concours Riftbound", ["riftbound"]),
]

AGENT = "veille-concours-perso/1.0"
MEMOIRE = "seen.json"
RAPPEL = "rappel.json"  # date du dernier rappel
LISTE = "concours.json"  # lu par la page index.html


def normaliser(texte):
    t = unicodedata.normalize("NFKD", texte.replace("’", " ")).encode("ascii", "ignore").decode().lower()
    return " " + re.sub(r"[^a-z0-9]+", " ", t).strip() + " "


def interessant(texte):
    t = normaliser(texte)
    return any(f" {mot} " in t for mot in MOTS)


def telecharger(url):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode(r.headers.get_content_charset() or "utf-8", "replace")


@functools.lru_cache(maxsize=None)
def lire_robots(racine):
    rp = urllib.robotparser.RobotFileParser()
    try:
        rp.parse(telecharger(racine + "/robots.txt").splitlines())
    except urllib.error.HTTPError as e:
        if e.code != 404:
            return None
        rp.parse([])
    return rp


def autorise(url):
    """Respecte le fichier robots.txt du site."""
    p = urllib.parse.urlsplit(url)
    rp = lire_robots(f"{p.scheme}://{p.netloc}")
    return rp is not None and rp.can_fetch(AGENT, url)


class Liens(HTMLParser):
    def __init__(self):
        super().__init__()
        self.liens, self.href = {}, None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            if self.href:
                self.liens.setdefault(self.href, "")

    def handle_data(self, data):
        if self.href:
            self.liens[self.href] += " " + data.strip()

    def handle_endtag(self, tag):
        if tag == "a":
            self.href = None


def lire_page(page, base, motif, tout_garder=False):
    p = Liens()
    p.feed(page)
    trouves = {}
    for href, texte in p.liens.items():
        url = urllib.parse.urljoin(base, href).split("#")[0]
        if not re.search(motif, url):
            continue
        slug = url.rstrip("/").split("/")[-1].removesuffix(".html").removesuffix(".php")
        slug = re.sub(r"-[0-9a-f]{4,}$", "", slug).replace("-", " ")
        titre = " ".join(texte.split())
        if len(titre) < 15:
            titre = slug
        if tout_garder or interessant(titre + " " + slug):
            trouves[url] = titre[:150]
    return trouves


def lire_flux(xml, mots_cles):
    trouves = {}
    for item in ET.fromstring(xml).iter("item"):
        titre, url = item.findtext("title", ""), item.findtext("link", "")
        t = normaliser(titre)
        if url and any(f" {m} " in t for m in mots_cles) and (" concours " in t or " gagne" in t):
            trouves[url] = titre[:150]
    return trouves


def collecter():
    tout, reussites = {}, 0
    for url, motif, tout_garder in PAGES:
        try:
            if not autorise(url):
                print("Interdit par robots.txt :", url)
                continue
            r = lire_page(telecharger(url), url, motif, tout_garder)
            print(len(r), "résultat(s) :", url)
            tout.update(r)
            reussites += 1
        except Exception as e:
            print("Erreur", url, e)
    for nom, url, motif in COMPTES:
        try:
            if not autorise(url):
                print("Interdit par robots.txt :", url)
                continue
            r = lire_page(telecharger(url), url, motif)
            print(len(r), "résultat(s) :", nom)
            for lien, titre in r.items():
                tout[lien] = f"[{nom}] {titre}"
            reussites += 1
        except Exception as e:
            print("Erreur", nom, e)
    for q, mots in RECHERCHES:
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {"q": q + " when:7d", "hl": "fr", "gl": "FR", "ceid": "FR:fr"})
        try:
            r = lire_flux(telecharger(url), mots)
            print(len(r), "résultat(s) :", q)
            tout.update(r)
            reussites += 1
        except Exception as e:
            print("Erreur", q, e)
    if not reussites:
        sys.exit("Aucune source lisible.")
    return tout


# Mettre True pour recevoir aussi les concours dont la date limite est introuvable.
GARDER_SANS_DATE = True

MOIS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet",
        "aout", "septembre", "octobre", "novembre", "decembre"]


def sans_accents(texte):
    return unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()


def date_limite(texte):
    """Première date annoncée comme fin de concours, ou None."""
    t = sans_accents(texte.replace("\u2019", "'")).replace("-", " ")
    debut = (r"(?:jusqu[' ]?au|fin le|fin du jeu|date limite|cloture le|"
             r"se termine le|termine depuis le|termine le|"
             r"du \d{1,2}(?:er)? [a-z]+\.? (?:\d{4} )?au)\W{0,5}"
             r"(?:(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche) )?")
    m = re.search(debut + r"(\d{1,2})(?:er)?(?:/(\d{1,2})/| (" + "|".join(MOIS) + r") )(\d{4})", t)
    if not m:
        return None
    jour, chiffre, nom, annee = m.groups()
    try:
        return datetime.date(int(annee), int(chiffre) if chiffre else MOIS.index(nom) + 1, int(jour))
    except ValueError:
        return None


def payant(texte):
    t = sans_accents(texte.replace("\u2019", "'"))
    return bool(re.search(r"(?<!sans )(?:achat obligatoire|obligation d'achat)|"
                          r"(?:sms|appel)s? surtaxe", t))


# Sites qui recensent les concours : sérieux, mais ils ne sont pas l'organisateur.
RECENSEURS = ["lepiratedujeu.com", "ledemondujeu.com", "concours-du-net.com", "bonsplansmania.fr"]
# Sites officiels d'organisateurs. Ajoutes-en quand tu en as vérifié un.
OFFICIELS = ["pika.fr", "dofus.com", "dofus-touch.com", "bragelonne.fr", "asus.com", "babelio.com"]
# (motif à chercher, points, explication)
ALERTES = [
    (r"coordonnees bancaires|carte bancaire|numero de carte|\brib\b|\biban\b", -40, "parle de coordonnées bancaires"),
    (r"frais de port|frais d'envoi|frais de livraison|frais de dossier", -20, "parle de frais"),
    (r"carte d'identite|piece d'identite|numero de securite sociale", -15, "parle de pièce d'identité"),
    (r"felicitations,? vous avez (?:ete selectionne|gagne)|cliquez vite|plus que quelques minutes",
     -25, "formules typiques d'arnaque"),
    (r"partenaires? commercia|offres de nos partenaires|transmises? a des tiers", -10,
     "tes données peuvent être partagées"),
]
BONUS = [
    (r"reglement", 8, "règlement mentionné"),
    (r"huissier|commissaire de justice", 8, "huissier mentionné"),
    (r"\bsiret\b|\brcs\b|\bsas\b|\bsarl\b|capital de", 7, "société identifiée"),
    (r"sans obligation d'achat", 5, "sans obligation d'achat"),
]


def fiabilite(url, texte, fin):
    """Renvoie (note de 0 à 100, raisons). Estimation par règles, pas une preuve."""
    p = urllib.parse.urlsplit(url)
    hote = (p.hostname or "").removeprefix("www.")

    def parmi(liste):
        return any(hote == d or hote.endswith("." + d) for d in liste)

    t = sans_accents(texte.replace("\u2019", "'"))
    score, raisons, plafond = 40, [], 85
    if parmi(OFFICIELS):
        score, plafond = 70, 95
        raisons.append("site officiel connu")
    elif parmi(RECENSEURS):
        score += 10
        raisons.append("fiche d'un site de recensement")
    else:
        raisons.append("site non répertorié")
    prudent = sans_mises_en_garde(t)
    for motif, points, raison in BONUS + ALERTES:
        if re.search(motif, prudent if points < 0 else t):
            score += points
            raisons.append(raison)
    if fin:
        score += 7
    else:
        score -= 10
        raisons.append("pas de date limite lisible")
    if p.scheme != "https":
        score -= 15
        raisons.append("connexion non sécurisée")
    if hote in ("bit.ly", "tinyurl.com", "t.co", "cutt.ly") or hote.endswith((".xyz", ".top", ".click", ".buzz")):
        score -= 30
        raisons.append("adresse suspecte ou raccourcie")
    if not texte:
        plafond = min(plafond, 50)
        raisons.append("page non lue")
    return max(0, min(plafond, score)), raisons


INSCRIPTION = "📝 inscription par formulaire"


def exige_amis(texte):
    """Vrai si le concours demande d'identifier (taguer) des amis."""
    t = sans_accents(texte.replace("\u2019", "'"))
    return bool(re.search(r"\btag(?:ue|uer|uez|ge|ger|gez|guer|guez)\b|"
                          r"\b(?:identifie[rz]?|mentionne[rz]?|invite[rz]?)\b(?: [\w()'+-]+){0,3}? "
                          r"(?:ami|personne|proche|pote|copain)", t))


def sur_inscription(texte):
    """Vrai si on participe en remplissant un formulaire."""
    t = sans_accents(texte.replace("\u2019", "'"))
    principe = re.search(r"\bprincipe\b(.{0,160})", t)  # fiches du Démon du Jeu
    if principe:
        return bool(re.search(r"coordonnees|formulaire|inscri|enregistre", re.split(r"je m'inscris|je me connecte|\bconditions\b", principe.group(1))[0]))
    return bool(re.search(r"(?:laissez|inscrivez|saisissez) vos coordonnees|formulaire de (?:participation|jeu)|"
                          r"rempli(?:r|ssez) (?:le|ce|un) formulaire", t))


def alertes_reglement(texte):
    """Clauses à connaître avant de participer. Recherche par mots : peut en rater."""
    t = sans_accents(texte.replace("\u2019", "'"))
    alertes = []
    auto = r"(?:automatis\w+|robots?\b|logiciels?|scripts?\b)"
    if any(re.search(auto, p) and re.search(r"interdi|exclu|disqualifi|nul|prohib|fraud|proscri", p)
           for p in re.split(r"(?<=[.;!?])\s+", t)):
        alertes.append("⚠️ participation automatisée interdite")
    if re.search(r"partenaires? commercia|offres de (?:nos|ses) partenaires|transmises? a (?:des tiers|(?:nos|ses) partenaires)", t):
        alertes.append("⚠️ partage possible de tes données")
    return alertes


def lire_reglement(url, page):
    """Suit le lien « règlement » de la fiche et renvoie les mentions à afficher."""
    for href, ancre in re.findall(r"""(?is)<a\b[^>]*?href=["']([^"']+)["'][^>]*>(.*?)</a>""", page):
        if "reglement" not in sans_accents(href + " " + ancre):
            continue
        lien_r = urllib.parse.urljoin(url, html.unescape(href)).split("#")[0]
        if not lien_r.startswith("http") or lien_r == url:
            continue
        try:
            if not autorise(lien_r):
                break
            brut = telecharger(lien_r)
        except Exception as e:
            print("Règlement illisible", lien_r, e)
            break
        if brut.startswith("%PDF") or lien_r.lower().endswith(".pdf"):
            return ["📄 règlement en PDF : à lire toi-même"]
        brut = re.sub(r"(?is)<(script|style|nav|header|footer)\b.*?</\1>", " ", brut)
        texte = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", brut)).split())
        if len(texte) < 1500:  # trop court pour être un règlement complet
            break
        return alertes_reglement(texte) or ["📄 règlement lu : rien de repéré"]
    return ["📄 règlement non lu"]


def verifier(url, titre):
    """Renvoie (à envoyer ?, date limite, (note, raisons))."""
    p = urllib.parse.urlsplit(url)
    texte = page = entete = page_brute = ""
    if autorise(url):
        page = telecharger(url)
        entete = page
        page = re.sub(r"(?is)<(script|style|nav|header|footer)\b.*?</\1>", " ", page)
        page_brute = page
        texte = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())
    titre = titre_lisible(titre, url, entete)
    fin = date_limite(url) or date_limite(titre) or date_limite(texte)
    if payant(titre + " " + texte) or exige_amis(titre + " " + texte):
        return False, fin, (0, []), titre
    score, raisons = fiabilite(url, texte, fin)
    if sur_inscription(texte):
        raisons.append(INSCRIPTION)
    mentions = lire_reglement(url, page_brute) if page_brute else ["📄 règlement non lu"]
    raisons += mentions + [a for a in alertes_reglement(texte) if a not in mentions]
    if fin is None:
        return GARDER_SANS_DATE, fin, (score, raisons), titre
    return fin >= datetime.date.today(), fin, (score, raisons), titre


def enregistrer(liste, vus):
    aujourdhui = datetime.date.today()
    limite = (aujourdhui - datetime.timedelta(days=30)).isoformat()
    # On retire les concours terminés, et ceux sans date au bout de 30 jours.
    liste[:] = [c for c in liste
                if (c["fin"] >= aujourdhui.isoformat() if c["fin"] else c["ajout"] >= limite)]
    for nom, contenu in ((MEMOIRE, vus[-20000:]), (LISTE, liste)):
        with open(nom, "w", encoding="utf-8") as f:
            json.dump(contenu, f, ensure_ascii=False)


def lien(titre, url):
    """Lien Discord cliquable, sans aperçu."""
    propre = titre.replace("[", "(").replace("]", ")")
    return f"[{propre}](<{url}>)"


def discord(message):
    data = json.dumps({"content": message[:2000], "allowed_mentions": {"parse": []}}).encode()
    req = urllib.request.Request(os.environ["DISCORD_WEBHOOK"], data=data,
                                 headers={"Content-Type": "application/json", "User-Agent": AGENT})
    for essai in range(5):
        try:
            urllib.request.urlopen(req, timeout=30).read()
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or essai == 4:
                raise
            time.sleep(float(e.headers.get("Retry-After") or 5))
    time.sleep(1)  # Discord limite le rythme d'envoi


def envoyer_groupes(blocs):
    """Envoie les alertes par paquets : 10 concours et 2000 caractères au plus par message."""
    paquet = []
    for bloc in blocs:
        if paquet and (len(paquet) == 10 or len("\n".join(paquet + [bloc])) > 2000):
            discord("\n".join(paquet))
            paquet = []
        paquet.append(bloc)
    if paquet:
        discord("\n".join(paquet))


# Avertissements des sites (« ne demande jamais de coordonnées bancaires ») : pas des alertes.
MISE_EN_GARDE = r"ne (?:vous )?(?:demande|demandera|communiquez|donnez|payez|envoyez)\w* jamais"


def sans_mises_en_garde(t):
    return " ".join(p for p in re.split(r"(?<=[.!?])\s+", t) if not re.search(MISE_EN_GARDE, p))


def titre_lisible(titre, url, page):
    """Remplace « Voir le concours » par le titre de la fiche, sinon par son adresse."""
    if not re.fullmatch(r"\W*(voir|voir le concours|voir le jeu|participer|je participe|en savoir plus|lire la suite)\W*",
                        sans_accents(titre).strip()):
        return titre
    m = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", page) or re.search(r"(?is)<title[^>]*>(.*?)</title>", page)
    trouve = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", m.group(1))).split()) if m else ""
    slug = url.rstrip("/").split("/")[-1].removesuffix(".html").removesuffix(".php")
    return (trouve or slug.replace("-", " "))[:150]


def rappel_avent(liste, maintenant=None):
    """Une fois par jour, à partir de 9 h (Paris), rappelle les calendriers en cours."""
    maintenant = maintenant or datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Paris"))
    jour = maintenant.date().isoformat()
    fait = json.load(open(RAPPEL)) if os.path.exists(RAPPEL) else None
    if maintenant.hour < 9 or fait == jour:
        return
    lignes = [f"• {lien(c['titre'][:100], c['url'])} (jusqu'au {c['fin'][8:10]}/{c['fin'][5:7]})"
              for c in liste
              if c["fin"] and c["fin"] >= jour
              and re.search(r" l?avent ", normaliser(c["titre"] + " " + c["url"]))]
    if not lignes:
        return
    message = "🎄 Calendriers de l'Avent à jouer aujourd'hui"
    for ligne in lignes:
        if len(message) + len(ligne) < 1990:
            message += "\n" + ligne
    discord(message)
    with open(RAPPEL, "w") as f:
        json.dump(jour, f)


VERSION = 4  # à augmenter quand le calcul des notes change


def recalculer(liste):
    """Revérifie les concours enregistrés par une ancienne version."""
    for c in list(liste):
        if c.get("v") == VERSION:
            continue
        try:
            _, fin, (score, raisons), titre = verifier(c["url"], c["titre"])
        except Exception as e:
            print("Recalcul impossible", c["url"], e)
            continue
        time.sleep(0.5)
        if not raisons:  # payant, ou demande d'identifier des amis
            liste.remove(c)
        else:
            c.update(score=score, raisons=raisons, titre=titre, v=VERSION,
                     fin=fin.isoformat() if fin else c["fin"])


def main():
    vus = json.load(open(MEMOIRE)) if os.path.exists(MEMOIRE) else []
    liste = json.load(open(LISTE, encoding="utf-8")) if os.path.exists(LISTE) else []
    recalculer(liste)
    deja = set(vus)
    blocs = []
    for url, titre in collecter().items():
        if url in deja:
            continue
        try:
            garder, fin, (score, raisons), titre = verifier(url, titre)
        except Exception as e:
            print("Fiche illisible", url, e)
            continue
        if garder:
            quand = f"fin le {fin:%d/%m/%Y}" if fin else "❓ SANS DATE : à vérifier"
            blocs.append(f"{'📝' if INSCRIPTION in raisons else '🎁'} {lien(titre, url)}\n{quand} · fiabilité {score}/100")
            liste.append({"url": url, "titre": titre, "score": score, "raisons": raisons,
                          "fin": fin.isoformat() if fin else None,
                          "ajout": datetime.date.today().isoformat(), "v": VERSION})
        vus.append(url)
        time.sleep(0.5)  # on ménage les sites
    print(len(blocs), "nouveau(x) concours")
    envoyer_groupes(blocs)
    # Enregistré après l'envoi : si Discord échoue, le prochain passage réessaie.
    enregistrer(liste, vus)
    rappel_avent(liste)


if __name__ == "__main__":
    main()
