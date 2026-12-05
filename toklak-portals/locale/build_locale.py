"""Builds locale/{yo,ig,ha}/LC_MESSAGES/django.po and .mo for TOKLAK's parent-facing strings.
Translations written for review by native speakers before wide rollout."""
import sys
from pathlib import Path

from babel.messages.catalog import Catalog
from babel.messages.mofile import write_mo
from babel.messages.pofile import write_po

ROOT = Path(sys.argv[1])
T = {  # msgid: (Yorùbá, Igbo, Hausa)
    # navigation groups
    "Overview": ("Àkópọ̀", "Nchịkọta", "Taƙaitawa"),
    "Learning": ("Ìkẹ́kọ̀ọ́", "Mmụta", "Koyo"),
    "Community": ("Àwùjọ", "Obodo", "Al'umma"),
    "Operations": ("Ìṣàkóso iṣẹ́", "Ọrụ", "Ayyuka"),
    "Insights": ("Ìjìnlẹ̀ òye", "Nghọta", "Bayanai"),
    "Intelligence": ("Òye ẹ̀rọ", "Ọgụgụ isi", "Basira"),
    "Administration": ("Ìṣàkóso", "Nchịkwa", "Gudanarwa"),
    "Account": ("Àkáǹtì", "Akaụntụ", "Asusu"),
    # modules
    "Dashboard": ("Ojú-ìwé àkọ́kọ́", "Peeji isi", "Shafin farko"),
    "Academics": ("Ẹ̀kọ́", "Agụmakwụkwọ", "Karatu"),
    "Students": ("Àwọn akẹ́kọ̀ọ́", "Ụmụ akwụkwọ", "Ɗalibai"),
    "Teachers & Staff": ("Olùkọ́ àti òṣìṣẹ́", "Ndị nkuzi na ndị ọrụ", "Malamai da ma'aikata"),
    "Classroom Activity Centre": ("Ìgbòkègbodò kíláàsì", "Ihe omume klaasị", "Ayyukan aji"),
    "Library": ("Ilé-ìkàwé", "Ọbá akwụkwọ", "Ɗakin karatu"),
    "FamilyLink": ("FamilyLink", "FamilyLink", "FamilyLink"),
    "School Connect": ("Ìfiránṣẹ́ ilé-ìwé", "Ozi ụlọ akwụkwọ", "Saƙonnin makaranta"),
    "Events & Calendar": ("Ìṣẹ̀lẹ̀ àti kàlẹ́ńdà", "Mmemme na kalenda", "Abubuwan da kalanda"),
    "Clubs, Sports & Activities": ("Ẹgbẹ́, eré ìdárayá", "Otu na egwuregwu", "Kungiyoyi da wasanni"),
    "Finance": ("Ìṣúná", "Ego", "Kuɗi"),
    "Campus Store": ("Ṣọ́ọ̀bù ilé-ìwé", "Ụlọ ahịa ụlọ akwụkwọ", "Shagon makaranta"),
    "Attendance": ("Wíwá sí ilé-ìwé", "Ọbịbịa", "Halarta"),
    "Human Resources": ("Ọ̀rọ̀ òṣìṣẹ́", "Ndị ọrụ", "Ma'aikata"),
    "Procurement": ("Ríra ọjà", "Ịzụta ihe", "Sayayya"),
    "Transport": ("Ọkọ̀ ilé-ìwé", "Njem", "Sufuri"),
    "Boarding & Accommodation": ("Ilé gbígbé", "Ebe obibi", "Masauki"),
    "Facilities & Maintenance": ("Ohun èlò àti àtúnṣe", "Ụlọ na nrụzi", "Kayayyaki da gyara"),
    "Health & Welfare": ("Ìlera àti àlàáfíà", "Ahụike na ọdịmma", "Lafiya da walwala"),
    "Security & Visitors": ("Ààbò àti àlejò", "Nchekwa na ndị ọbịa", "Tsaro da baƙi"),
    "Reports & Analytics": ("Ìjábọ̀", "Akụkọ", "Rahotanni"),
    "Omega (AI)": ("Omega (AI)", "Omega (AI)", "Omega (AI)"),
    "Certificates & Alumni": ("Ìwé-ẹ̀rí", "Asambodo", "Takardun shaida"),
    "Complaints & Support": ("Ẹ̀dùn ọkàn àti ìrànlọ́wọ́", "Mkpesa na enyemaka", "Ƙorafi da taimako"),
    "Notifications": ("Ìfitónilétí", "Ọkwa", "Sanarwa"),
    "Subscription & Billing": ("Ìforúkọsílẹ̀ àti ìsanwó", "Ndebanye aha na ịkwụ ụgwọ", "Biyan kuɗin sabis"),
    "Integrations": ("Ìsopọ̀", "Njikọ", "Haɗin kai"),
    "Settings": ("Ètò", "Ntọala", "Saituna"),
    "Help & Documentation": ("Ìrànlọ́wọ́", "Enyemaka", "Taimako"),
    # personal navigation
    "My children": ("Àwọn ọmọ mi", "Ụmụ m", "'Ya'yana"),
    "My record": ("Àkọsílẹ̀ mi", "Ndekọ m", "Bayanaina"),
    "My CBT tests": ("Ìdánwò CBT mi", "Ule CBT m", "Jarrabawar CBT ta"),
    "Safety & pickup": ("Ààbò àti gbígbé ọmọ", "Nchekwa na ịkpọrọ nwa", "Tsaro da ɗaukar yaro"),
    "Gate: child pickup": ("Ẹnu-ọ̀nà: gbígbé ọmọ", "Ọnụ ụzọ: ịkpọrọ nwa", "Ƙofa: ɗaukar yaro"),
    "Data requests": ("Ìbéèrè dátà", "Arịrịọ data", "Buƙatun bayanai"),
    "My staff record & payslips": ("Àkọsílẹ̀ iṣẹ́ àti owó oṣù mi", "Ndekọ ọrụ m na akwụkwọ ụgwọ", "Bayanan aikina da albashi"),
    "My data & privacy": ("Dátà mi àti àṣírí", "Data m na nzuzo", "Bayanaina da sirri"),
    # top bar / Omega dock
    "Switch school…": ("Yí ilé-ìwé padà…", "Gbanwee ụlọ akwụkwọ…", "Canja makaranta…"),
    "Install app": ("Fi app sórí fóònù", "Wụnye app", "Saka manhaja"),
    "Log out": ("Jáde", "Pụọ", "Fita"),
    "Ask Omega": ("Bi Omega", "Jụọ Omega", "Tambayi Omega"),
    "New chat": ("Ìjíròrò tuntun", "Mkparịta ụka ọhụrụ", "Sabuwar hira"),
    "New": ("Tuntun", "Ọhụrụ", "Sabo"),
    "What should I do?": ("Kí ni kí n ṣe?", "Gịnị ka m ga-eme?", "Me zan yi?"),
    "Send": ("Fi ránṣẹ́", "Ziga", "Aika"),
    "Omega has prepared this. Nothing has been saved yet.": (
        "Omega ti pèsè èyí. Kò tíì sí ohun tí a fi pamọ́.", "Omega akwadoola nke a. Ọ dịbeghị ihe echekwara.",
        "Omega ya shirya wannan. Ba a ajiye komai ba tukuna."),
    "Confirm": ("Fọwọ́sí", "Kwado", "Tabbatar"),
    "Cancel": ("Fagilé", "Kagbuo", "Soke"),
    # parent portal
    "Not linked yet": ("Kò tíì so pọ̀", "Ejikọbeghị", "Ba a haɗa ba tukuna"),
    "Waiting for verification": ("Ń dúró de ìjẹ́rìísí", "Na-echere nkwenye", "Ana jiran tabbatarwa"),
    "No children to show": ("Kò sí ọmọ láti fihàn", "Enweghị ụmụaka a ga-egosi", "Babu yara da za a nuna"),
    "The school hasn't shared attendance with you.": (
        "Ilé-ìwé kò tíì pín àkọsílẹ̀ wíwá pẹ̀lú rẹ.", "Ụlọ akwụkwọ ekereghị gị ndekọ ọbịbịa.",
        "Makaranta ba ta raba bayanan halarta da kai ba."),
    "Results": ("Èsì ìdánwò", "Nsonaazụ", "Sakamako"),
    "View report card": ("Wo káàdì èsì", "Lee kaadị akụkọ", "Duba katin sakamako"),
    "The school hasn't shared results with you.": (
        "Ilé-ìwé kò tíì pín èsì pẹ̀lú rẹ.", "Ụlọ akwụkwọ ekereghị gị nsonaazụ.",
        "Makaranta ba ta raba sakamako da kai ba."),
    "Fees": ("Owó ilé-ìwé", "Ụgwọ akwụkwọ", "Kuɗin makaranta"),
    "See invoices and receipts": ("Wo ìwé owó àti ìwé ìsanwó", "Lee akwụkwọ ụgwọ na nnata", "Duba takardun kuɗi da rasit"),
    "The school hasn't shared fees with you.": (
        "Ilé-ìwé kò tíì pín ọ̀rọ̀ owó pẹ̀lú rẹ.", "Ụlọ akwụkwọ ekereghị gị ụgwọ akwụkwọ.",
        "Makaranta ba ta raba bayanan kuɗi da kai ba."),
    "Class activities & events": ("Ìgbòkègbodò kíláàsì àti ìṣẹ̀lẹ̀", "Ihe omume klaasị na mmemme", "Ayyukan aji da abubuwan da ke faruwa"),
    "Photos from class": ("Àwòrán láti kíláàsì", "Foto si klaasị", "Hotuna daga aji"),
    "School calendar": ("Kàlẹ́ńdà ilé-ìwé", "Kalenda ụlọ akwụkwọ", "Kalandar makaranta"),
    "Messages & class group": ("Ìfiránṣẹ́ àti ẹgbẹ́ kíláàsì", "Ozi na otu klaasị", "Saƙonni da rukunin aji"),
    # safety page
    "Safety & consent": ("Ààbò àti ìfọwọ́sí", "Nchekwa na nkwenye", "Tsaro da yarda"),
    "Who can collect %(name)s": ("Ta ni ó lè gbé %(name)s", "Ònye nwere ike ịkpọrọ %(name)s", "Wa zai iya ɗaukar %(name)s"),
    "One-time pickup code": ("Kóòdù gbígbé ọmọ ẹ̀ẹ̀kan", "Koodu ịkpọrọ nwa otu ugboro", "Lambar ɗaukar yaro ta sau ɗaya"),
    "Create code": ("Ṣe kóòdù", "Mepụta koodu", "Ƙirƙiri lamba"),
    "Recent pickups": ("Gbígbé ọmọ láìpẹ́", "Ịkpọrọ nwa n'oge na-adịbeghị anya", "Ɗaukar yaro na kwanan nan"),
    "Your choices": ("Àṣàyàn rẹ", "Nhọrọ gị", "Zaɓinka"),
    "Save choices": ("Fi àṣàyàn pamọ́", "Chekwaa nhọrọ", "Ajiye zaɓi"),
    "Approved": ("A ti fọwọ́sí", "Akwadoro", "An amince"),
    "Waiting for school": ("Ń dúró de ilé-ìwé", "Na-echere ụlọ akwụkwọ", "Ana jiran makaranta"),
    # fees page
    "Fees & payments": ("Owó ilé-ìwé àti ìsanwó", "Ụgwọ akwụkwọ na ịkwụ ụgwọ", "Kuɗin makaranta da biya"),
    "How to pay": ("Bí a ṣe ń sanwó", "Otu esi akwụ ụgwọ", "Yadda ake biya"),
    "Paid": ("Ti san", "Akwụọla", "An biya"),
}
for i, code in enumerate(("yo", "ig", "ha")):
    cat = Catalog(locale=code, project="TOKLAK PORTALS", version="0.9", charset="utf-8")
    for msgid, tr in T.items():
        cat.add(msgid, tr[i])
    d = ROOT / "locale" / code / "LC_MESSAGES"
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "django.po", "wb") as f:
        write_po(f, cat, width=120)
    with open(d / "django.mo", "wb") as f:
        write_mo(f, cat)
print(len(T), "strings")
