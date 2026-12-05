# İki proje arasından seçerek yapılan Python onarımı

Çağıran uygulama her projeye ait Python depo dosyasını açıkça verdi. Gerçek OpenClaw, yapılandırmayı doğrulayıp seçilen projeleri bildirdi. Betik bu listeyi çalışma alanı ve depo dosyasına göre grupladı. Bulguları üretme, notu taşıma ve sonucu yeni süreçte okuma işlerini Python SDK yaptı. Deneme boyunca OpenClaw veritabanı oluşturulmadı.

| Uygulamanın seçimi | Yeniden açıldığında gözlenen sonuç |
| --- | --- |
| Yalnız Alice | Kapanmış bir sürecin yarım bıraktığı not Alice’in mevcut izleyicisine taşındı. İzleyici kimliği korundu. Bob’un notu dosyada kaldı. |
| Yalnız Bob | Bob için izleyici oluşturuldu ve notu taşındı. Alice’in yarım kalmış işlemi olduğu gibi durdu. |
| Alice ve Bob, ayrı projeler | İki farklı çalışma alanındaki notların her biri kendi Python deposuna taşındı. |
| Alice ve Bob, ortak proje | İkisi aynı fiziksel kaynak dosyasını ve aynı Python depo dosyasını paylaştı. Her iki izleyiciye kaynaktaki aynı not yazıldı. |

Dört durumda da seçilen izleyicinin not sürümü 1 oldu. İşlem Carol’un üçüncü projesinden başlatıldı. Carol’un depo dosyası, notu ve bekleyen kaynak dosyası her seferinde korundu. İki ayrı Python deposunun aynı fiziksel kaynak dosyasını taşımaya çalışması bu dört örneğin kapsamı dışında.

**Puan etkisi +0.** Bulgu içindeki `fixHint` Python’a ait `python -m memory_core.heartbeat_repair …` komutunu gösteriyor. Yarım kalan işlemde aynı komut `message` içinde de geçiyor. Sabit OpenClaw kaynağı bu iki yerde `openclaw doctor --fix` öneriyor (`src/commands/doctor-heartbeat-scratch-migration.ts`). İki projeyi seçme işlemi betikte yapıldı. Betik onarım için Python API’sini çağırdı. Kullanıcıya gösterilen kabuk komutlarının çalıştırılması ve iki ürünün aynı tanıyı vermesi bu deneyle doğrulanmadı. [22 geçmişteki OpenClaw onarımları](README.md)

## Özgün kaynaklar

`explicit-python-repair.tar.xz`, betik ve raporun ilk ölçümdeki baytlarını içerir. Deneme dosyaları ve depolar arşive alınmadı. Kaynağı mühürlenen beş SDK dosyası `97a38b31c17079a6a0b9d713255436400ef0570c` sürümündeki dosyalarla birebir eşleşiyor. Aşağıdaki SHA-256 değerleri, iki özgün arşiv üyesini ve raporda mühürlenen SDK kaynaklarını doğrular.

```text
66777cae112e80bd67de73d46ebba9a70db978b1bb59d2eeb9b897094c3f43c2  observe.py (7378 bayt)
c3c0b58b5e9fad37eae9da71ab2d9c839fe9509d9afab4bdd83869982968b7ca  summary.json (25468 bayt)
27bd1071d5e041256bcf1bce4ec7de65f1139dfafbc7b9e88d66709e4ff4bd20  memory_core/automation.py
26e609b48e6013fcf287e81e61b3857c3b30ba2fba36bb8332b01e0052f1b671  memory_core/heartbeat_migration.py
632d0ef3e7f7859119623046b63935439c88be249c106939399a1c4343015d3b  memory_core/heartbeat_ownership.py
3ba6999f64b0ee5c9023b2f1430a49994b0e9897301f7a8f7455db3d93166e51  memory_core/heartbeat_scratch.py
2c4531dce0ed28d683c14496cfc23172b10887ee3e6adfbb80f3f7275763948d  memory_core/heartbeat_repair.py
```

Ayrıca ölçüm ortamındaki dağıtımın giriş dosyası ve Node çalıştırılabilir dosyası doğrulandı. OpenClaw v2026.9.9 paketinin `dist/build-info.json` dosyası `bcfc88812a35243893585dbeca87ca41b48272ca` commit’ini bildiriyor. `openclaw.mjs` SHA-256 değeri `aa8606ca0d62ff133ef5b7bd2323ec8ff3f8eb384404399cd5e742918d63b0a1`. Linux Node v24.16.0 ikilisinin SHA-256 değeri `b2959781cc5a74c357ffa02367efa8a0330cbb1c9cb347732fdfaaaca381cbcd`. Bu iki karma özgün raporun dışında denetlendi.

## Başka bir kurulumda tekrarlama

Linux’ta bağımlılıkları kurulmuş SDK ve OpenClaw dizinlerini, belirtilen Node ikilisini ve henüz oluşturulmamış bir çıktı dizinini verin. Komutu bu belgenin dizininde, SDK bağımlılıklarının bulunduğu Python ortamından çalıştırın.

```bash
python replay_explicit.py \
  --sdk-root /path/to/memory-core \
  --release-root /path/to/node_modules/openclaw \
  --node /path/to/node-v24.16.0/bin/node \
  --output /path/to/new-run
```

Tekrar aracı arşivin içeriğini ve yukarıdaki kaynakları doğrular. Özgün betik yeni çıktı dizinine aynen çıkarılır. Araç o süreç içinde SDK ve komutların kurulum yollarını yeni konumlara yönlendirir. Dört örneğin kontrolleri başarıyla geçtiğinde `run-*/summary.json` oluşturulur. Yeni raporda dosya yolları, süreç numaraları ve izleyici kimlikleri o çalışmaya aittir.
