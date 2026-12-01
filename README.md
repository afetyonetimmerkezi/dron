# AFAD Hava Aracı Görev ve Envanter Yönetim Sistemi

Türkçe Django uygulaması. Kurum kurulumunda PostgreSQL kullanır. Personel yetkili olduğu il ve birimlere kayıt girer. Merkez yöneticisi 81 ilin icmalini, envanterini ve işlem geçmişini görür.

## Yerel deneme

Python 3.11 veya üzerini kullanın. Bu deneme, kendi bilgisayarınızda SQLite ile çalışır.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export AFAD_DEV=1 AFAD_SQLITE=1
python manage.py migrate
python manage.py initialize
python manage.py createsuperuser
python manage.py demo_data
python manage.py runserver 127.0.0.1:8000
```

Tarayıcıda http://127.0.0.1:8000 adresini açın. Yönetici için kullanıcı adı olarak kurumsal e-posta ve parola belirleyin. Kurgusal örnekler için kullanılan `demo_data` isteğe bağlıdır. Bir personel hesabını denemek için giriş ekranından kayıt talebi gönderin. Yönetici hesabıyla **Kullanıcılar** sayfasında il/birim seçin ve hesabı etkinleştirin.

## Kurum sunucusunda kurulum

1. PostgreSQL’de uygulamaya ayrılmış bir veritabanı ve kullanıcı oluşturun. Uygulama portunu ve veritabanı erişimini kurum ağıyla sınırlandırın.
2. `.env.example` içindeki değerleri servis ortamına aktarın. Güçlü bir `AFAD_SECRET_KEY`, PostgreSQL bağlantısı ve SMTP hesabı tanımlayın. `AFAD_DEV` ve `AFAD_SQLITE` kullanmayın. Personel kayıtlarında kabul edilen e-posta alan adlarını `AFAD_EMAIL_DOMAINS` ile belirleyin.
3. `python manage.py migrate`, `python manage.py initialize`, `python manage.py createsuperuser` ve `python manage.py collectstatic --noinput` komutlarını çalıştırın. İlk yönetici hesabını terminal üzerinden oluşturun.
4. WSGI servisi için `gunicorn --bind 127.0.0.1:8000 wsgi:application` kullanın. Önüne HTTPS ters vekili kurun. `/static/` yolunu toplanan `staticfiles/` dizinine bağlayın. `AFAD_TRUST_HTTPS_PROXY=1` kullanıldığında vekil, istemciden gelen `X-Forwarded-Proto` başlığını silip kendi güvenilir değeriyle değiştirmelidir. Giriş, kayıt ve parola sıfırlama uçlarında istek hızını kurum vekilinde sınırlayın.
5. Canlıya geçmeden önce gerçek kurum SMTP teslimini, kullanıcı onay sürecini ve yedekten geri yüklemeyi deneme ortamında doğrulayın.

### Güncelleme, yedek ve geri yükleme

Güncelleme öncesi yedek alın. Yeni sürümde bağımlılıkları kurup `python manage.py migrate` ve `python manage.py collectstatic --noinput` çalıştırın. Ardından servisi yeniden başlatın. `initialize` il ve birim tanımlarını tekrar çalıştırmaya uygundur.

```sh
pg_dump --format=custom --file=afad.dump "$PGDATABASE"
pg_restore --exit-on-error --single-transaction --dbname=afad_geri_yukleme afad.dump
```

Geri yükleme için önceden boş bir veritabanı oluşturun. Önce bir deneme ortamında il, kullanıcı, görev ve işlem geçmişi sayılarını karşılaştırın. Yedekleri erişim kontrollü ve şifreli saklayın.

## Excel ve rapor kuralları

| Tür | Excel alanları |
|---|---|
| Dron | C görev sayısı, D kurum, E uçuş saati, F canlı, G cenaze, H hayvan |
| İHA | I görev sayısı, J kurum, K uçuş saati, L canlı, M cenaze |
| Helikopter | N görev sayısı, O kurum, P uçuş saati, Q canlı, R cenaze |
| Uçak | S görev sayısı, T kurum, U uçuş saati, V canlı, W cenaze, X organ nakli |

Yönetici menüsünde **Excel aktarımı** ekranını açın. Dosyayı seçip **Önizle** düğmesine basın. Yeni ve değişecek kayıtların sayısını inceleyip **Tüm görev kayıtlarını yükle** düğmesiyle aktarımı başlatın.

2024, 2025, 2026 ve 2027 başlangıçta tanımlıdır. İcmal ve il görev listesi varsayılan olarak içinde bulunulan tanımlı yılı açar. Tüm yıllar ayrıca seçilebilir. Yeni görev formu seçili yılı taşır ve kayıttan sonra görev listesi kaydedilen yıla döner.

Sayfa adı görev yılıdır. İl B sütunundan alınır. Kaynak Excel’in 4–84. satırları değerlendirilir. Boş görev grubu, 85. satırdaki toplamlar, açıklamasız 86. satır ve formül icmalleri kayıt üretmez. Mevcut bir görev kaydında boş Excel hücresi önceki değeri korur. Sayısal uçuş saati en yakın dakikaya çevrilir. Yeni Excel kayıtları varsayılan il müdürlüğüne atanır, mevcut kayıtlar kendi biriminde güncellenir. Dışa aktarılan icmal raporlama amaçlıdır ve kaynak giriş şablonu biçiminden farklıdır.

Cihaz adedi, bağlantı durumu ve kaza kırım sonuçları kayıtlar üzerinden hesaplanır. İl, **Envanter Bildirimi** sekmesinden cihazı bulunmadığını bildirebilir. Boş değer ile bildirilen sıfır ayrı gösterilir. HGYS durumu personelin beyanına dayanır. Görev yılı güncel cihazları etkilemez. Ödenek mali yılı bağımsız filtrelenir.

## Harita verisi

Kaynak geoBoundaries gbOpen TUR ADM1, 81 il. Esas alınan sınır yılı 2021. Veri sağlayıcısı OpenStreetMap / OSM Boundaries. geoBoundaries kayıt kimliği TUR-ADM1-25984515. Sağlayıcı kaydı Creative Commons Attribution-ShareAlike 2.0 bildiriyor. Uygulama sadeleştirilmiş coğrafi dosyayı yerel olarak sunar ve ShapeISO kodlarını il kodlarıyla eşleştirir.

- [geoBoundaries veri kaydı](https://www.geoboundaries.org/api/current/gbOpen/TUR/ADM1/)
- [OpenStreetMap atıf ve lisans bilgisi](https://www.openstreetmap.org/copyright)

## Kabul testleri

`python manage.py test` komutu kullanıcı onayı ve pasifleştirmeyi, il/birim erişimini, Excel önizleme ve tekrar aktarımını, 81 il kodunu, filtreli Excel çıktısını, pert ve HGYS hesaplarını, operatör sayılarını ve eski form çakışmasını sınar. PostgreSQL testinde ilgili kullanıcı boş test veritabanı oluşturabilmelidir. `AFAD_DEV=1 AFAD_SQLITE=1` ile yerelde geçici SQLite test veritabanı kullanılabilir.
