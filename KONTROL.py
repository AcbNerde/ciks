#!/usr/bin/env python3
# coding: utf-8

from cloudscraper import CloudScraper
from urllib.parse import urlparse, urlunparse
import os, re, logging

logging.basicConfig(level=logging.INFO, format='[%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


class MainUrlUpdater:
    # AcbNerde/ciks: Cloudstream modülleri providers/ altında
    PROVIDERS_DIR = "providers"
    # Taranmayacak özel klasörler (providers/ içinde olsa bile)
    ATLA = {"__Temel", "gradle", "build", ".gradle"}

    def __init__(self, base_dir="."):
        self.base_dir = base_dir
        self.oturum = CloudScraper()

    @property
    def providers_kok(self):
        return os.path.join(self.base_dir, self.PROVIDERS_DIR)

    @property
    def eklentiler(self):
        kok = self.providers_kok
        if not os.path.isdir(kok):
            logger.error("providers/ dizini bulunamadı: %s", kok)
            return []
        try:
            candidates = [
                d for d in os.listdir(kok)
                if os.path.isdir(os.path.join(kok, d))
                   and not d.startswith(".")
                   and d not in self.ATLA
            ]
            return sorted(candidates)
        except FileNotFoundError:
            logger.error("providers/ dizini bulunamadı: %s", kok)
            return []

    def _kt_dosyasini_bul(self, eklenti, dosya_adi):
        start = os.path.join(self.providers_kok, eklenti)
        for kok, _alt, dosyalar in os.walk(start):
            if dosya_adi in dosyalar:
                return os.path.join(kok, dosya_adi)
        return None

    @property
    def kt_dosyalari(self):
        result = []
        for eklenti in self.eklentiler:
            kt_path = self._kt_dosyasini_bul(eklenti, f"{eklenti}.kt")
            if kt_path:
                result.append((eklenti, kt_path))
            else:
                logger.debug("KT dosyası bulunamadı: providers/%s/%s.kt", eklenti, eklenti)
        return result

    def _mainurl_bul(self, kt_dosya_yolu):
        try:
            with open(kt_dosya_yolu, "r", encoding="utf-8") as file:
                icerik = file.read()
                if m := re.search(r'override\s+var\s+mainUrl\s*=\s*["\']([^"\']+)["\']', icerik):
                    return m[1]
        except Exception:
            logger.exception("Dosya okunamadı: %s", kt_dosya_yolu)
        return None

    def _mainurl_guncelle(self, kt_dosya_yolu, eski_url, yeni_domain):
        """
        mainUrl'yi günceller. Domain değişirken eski path korunur:
          https://eski.com/api/foo  ->  https://yeni.com/api/foo
        """
        if not eski_url:
            logger.warning("[_mainurl_guncelle] eski_url boş, atlandı: %s", kt_dosya_yolu)
            return False
        if not yeni_domain:
            logger.warning("[_mainurl_guncelle] yeni_domain boş, atlandı: %s", kt_dosya_yolu)
            return False

        try:
            # Yeni tam URL: eski URL'nin path/query/fragment'ini koru, sadece scheme+netloc değiştir
            eski_parsed = urlparse(eski_url if re.match(r'^[a-zA-Z]+://', eski_url) else f"http://{eski_url}")
            yeni_parsed = urlparse(yeni_domain)
            yeni_tam_url = urlunparse((
                yeni_parsed.scheme or eski_parsed.scheme or "https",
                yeni_parsed.netloc,
                eski_parsed.path,
                eski_parsed.params,
                eski_parsed.query,
                eski_parsed.fragment,
            ))

            with open(kt_dosya_yolu, "r+", encoding="utf-8") as file:
                icerik = file.read()
                yeni_icerik, adet = re.subn(
                    r'(override\s+var\s+mainUrl\s*=\s*["\'])([^"\']+)(["\'])',
                    lambda m: m.group(1) + yeni_tam_url + m.group(3),
                    icerik,
                    flags=re.IGNORECASE
                )
                if adet == 0:
                    logger.warning("[!] Beklenen atama bulunamadı, fallback replace deneniyor: %s", kt_dosya_yolu)
                    yeni_icerik = icerik.replace(eski_url, yeni_tam_url)

                if yeni_icerik == icerik:
                    logger.info("[i] Değişiklik yok: %s", kt_dosya_yolu)
                    return False

                file.seek(0)
                file.write(yeni_icerik)
                file.truncate()
            return True
        except Exception:
            logger.exception("[!] _mainurl_guncelle başarısız: %s -> %s (%s)", eski_url, yeni_domain, kt_dosya_yolu)
            return False

    def _versiyonu_artir(self, build_gradle_yolu):
        # versionName değil, sadece 'version = N' satırını artırır
        try:
            with open(build_gradle_yolu, "r+", encoding="utf-8") as file:
                icerik = file.read()
                version_match = re.search(
                    r'(^\s*version\s*=\s*["\']?)(\d+)(["\']?\s*(?://.*)?$)',
                    icerik, flags=re.MULTILINE
                )
                if version_match:
                    eski_versiyon = int(version_match[2])
                    yeni_versiyon = eski_versiyon + 1
                    yeni_icerik = (
                        icerik[:version_match.start(2)]
                        + str(yeni_versiyon)
                        + icerik[version_match.end(2):]
                    )
                    file.seek(0)
                    file.write(yeni_icerik)
                    file.truncate()
                    return yeni_versiyon
                else:
                    logger.warning("Versiyon satırı bulunamadı (pattern mismatch): %s", build_gradle_yolu)
        except FileNotFoundError:
            logger.warning("build.gradle.kts bulunamadı: %s", build_gradle_yolu)
        except Exception:
            logger.exception("Versiyon arttırılamadı: %s", build_gradle_yolu)
        return None

    def _sadece_domain_al(self, url):
        if not url:
            return None
        try:
            parsed = urlparse(url if re.match(r'^[a-zA-Z]+://', url) else f"http://{url}")
            if not parsed.netloc:
                return None
            # Şema farkı yanlış negatif üretmesin diye normalize edilmiş döndür
            return f"{parsed.scheme or 'https'}://{parsed.netloc}"
        except Exception:
            logger.exception("_sadece_domain_al hata: %s", url)
            return None

    def _domain_esit_mi(self, a, b):
        """http/https farkını yok sayarak domain karşılaştırır."""
        if not a or not b:
            return False
        pa, pb = urlparse(a), urlparse(b)
        return (pa.netloc.lower() == pb.netloc.lower())

    @property
    def mainurl_listesi(self):
        result = {}
        for eklenti, kt_dosya_yolu in self.kt_dosyalari:
            mainurl = self._mainurl_bul(kt_dosya_yolu)
            if mainurl:
                result[eklenti] = (kt_dosya_yolu, mainurl)
            else:
                logger.warning("[!] mainUrl bulunamadı: %s", kt_dosya_yolu)
        return result

    def _final_url_al(self, mainurl, mainurl_sadece_domain):
        denemeler = []
        denemeler.append(("tam", mainurl))
        if mainurl_sadece_domain and mainurl_sadece_domain != mainurl:
            denemeler.append(("domain", mainurl_sadece_domain))

        for etiket, url in denemeler:
            try:
                istek = self.oturum.get(url, allow_redirects=True, timeout=15)
                final = getattr(istek, "url", None) or istek.geturl()
                logger.info(f"[+] {etiket} istek OK ({istek.status_code}): {url} -> {final}")
                if final:
                    return final
            except Exception:
                logger.warning(f"[!] {etiket} istek başarısız: {url}")

        return None

    def guncelle(self):
        for eklenti_adi, (dosya, mainurl) in self.mainurl_listesi.items():
            logger.info(f"[~] Kontrol Ediliyor : {eklenti_adi}")

            if not mainurl:
                logger.warning("[!] mainUrl boş, atlandı: %s", dosya)
                continue

            mainurl_sadece_domain = self._sadece_domain_al(mainurl)
            if not mainurl_sadece_domain:
                logger.warning("[!] mainUrl parse edilemedi, atlandı: %s -> %s", dosya, mainurl)
                continue

            final_url = self._final_url_al(mainurl, mainurl_sadece_domain)
            if not final_url:
                logger.warning("[!] Final URL alınamadı, atlandı: %s", mainurl)
                continue

            final_url = final_url.rstrip('/')
            yeni_domain = self._sadece_domain_al(final_url)

            if not yeni_domain:
                logger.warning("[!] Yeni domain belirlenemedi, atlandı: %s", dosya)
                continue

            # http/https farkı yok sayılarak karşılaştır
            if self._domain_esit_mi(mainurl_sadece_domain, yeni_domain):
                logger.info(f"[i] Değişiklik yok: {mainurl_sadece_domain} ~ {yeni_domain}")
                continue

            try:
                changed = self._mainurl_guncelle(dosya, mainurl, yeni_domain)
                if changed:
                    build_gradle_yolu = os.path.join(
                        self.providers_kok, eklenti_adi, "build.gradle.kts"
                    )
                    yeni_v = self._versiyonu_artir(build_gradle_yolu)
                    if yeni_v is not None:
                        logger.info(f"[»] {mainurl} -> {yeni_domain} (version -> {yeni_v})")
                    else:
                        logger.info(f"[»] {mainurl} -> {yeni_domain} (version artışı yapılmadı)")
                else:
                    logger.info("[i] Dosya güncellenmedi (değişiklik tespit edilmedi): %s", dosya)
            except Exception:
                logger.exception("[!] Güncelleme sırasında beklenmedik hata: %s", dosya)


if __name__ == "__main__":
    updater = MainUrlUpdater(base_dir=".")
    updater.guncelle()
