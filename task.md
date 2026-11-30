# PRD Tugas 3: Tanda tangan digital dokumen PDF

Nov 30, 2026 · @Benedictus Ryu Gunawan

Pemilik data bisa menandatangani PDF di SiArsip (surat rujukan, informed consent, resume medis) dengan kunci privat RSA-3072 miliknya. Tanda tangan disematkan di dalam PDF sebagai CMS/PKCS#7 sehingga bisa diverifikasi oleh SiArsip dan oleh Adobe Acrobat Reader. Logika penandatanganan dan verifikasi (padding PKCS#1 v1.5, eksponensiasi RSA, ByteRange, verifikasi rantai sertifikat) ditulis sendiri. Tenggat pengumpulan Dec 1, 2026, 15.00.

## Skenario: kenapa tanda tangan digital dibutuhkan

Setelah Tugas 2, data pasien bisa berpindah dari dokter perujuk ke dokter penerima. Enkripsi menjaga kerahasiaan selama berpindah, tetapi tidak membuktikan siapa yang menulis dokumen dan apakah isinya masih sama. Surat rujukan, informed consent, dan resume medis justru butuh dua hal itu: penerima harus yakin surat benar dari dr. Sari dan dosis atau diagnosis di dalamnya tidak diubah.

Hari ini klinik kecil memakai tanda tangan basah yang di-scan. Scan itu bisa disalin ke dokumen lain, dan PDF bisa diedit tanpa jejak. Tanda tangan digital mengikat isi PDF byte per byte ke kunci privat penandatangan, sehingga satu byte berubah saja langsung terdeteksi.

**Siapa menandatangani apa.**

| Pihak | Peran | Contoh |
| --- | --- | --- |
| Pemilik data (dokter/nakes pengunggah) | Menandatangani PDF miliknya dengan kunci privat sendiri | dr. Sari menandatangani surat rujukan pasien luka diabetes sebelum dibagikan |
| SiArsip | Memverifikasi setiap PDF bertanda tangan saat dibuka atau diunggah untuk diperiksa | Lencana “Tanda tangan sah: dr. Sari, 30 Nov 2026 10.12” di daftar file |
| Penerima berbagi (peminta Tugas 2) | Memverifikasi file bersama di SiArsip; tidak bisa menandatangani | dr. Andi memastikan surat rujukan asli dan belum diubah |
| Pihak ketiga di luar SiArsip | Memverifikasi di pembaca PDF (Adobe Acrobat Reader) setelah mempercayai sertifikat SiArsip Root CA | Bagian rekam medis rumah sakit rujukan, pasien, atau verifikator klaim |

**Dasar hukum (untuk laporan, perlu dicek ulang).** UU ITE Pasal 11 memberi tanda tangan elektronik kekuatan hukum bila data pembuatannya hanya dikuasai penanda tangan dan perubahan setelah penandatanganan dapat diketahui. PP 71/2019 membedakan tanda tangan elektronik tersertifikasi (oleh PSrE seperti BSrE) dan tidak tersertifikasi. Tanda tangan SiArsip termasuk tidak tersertifikasi karena memakai CA internal.

## Ruang lingkup dan user stories

Tugas 3 menambah satu kemampuan: menandatangani dan memverifikasi PDF. Fitur Tugas 1 (tiga cipher, envelope encryption, steganografi) dan Tugas 2 (berbagi key) tetap dan tidak diubah; PDF bertanda tangan disimpan terenkripsi seperti file lain.

**Masuk**

- Pembangkitan pasangan kunci tanda tangan RSA-3072 per akun saat pertama kali menandatangani, dilindungi PIN tanda tangan.
- Sertifikat X.509 per akun yang diterbitkan SiArsip Root CA.
- Menandatangani PDF milik sendiri; hasilnya salinan baru bertanda tangan, file asli tetap ada.
- Tanda tangan tertanam di PDF (CMS/PKCS#7 detached di kamus /Sig), dengan kotak tanda tangan tampak di halaman terakhir.
- Verifikasi di SiArsip: untuk file yang tersimpan, file bersama (Tugas 2), dan PDF yang diunggah hanya untuk diperiksa.
- Unduh sertifikat SiArsip Root CA agar pembaca PDF pihak ketiga bisa memverifikasi (nilai tambahan).
- Pencabutan kunci dan pembuatan kunci baru, serta log aktivitas.

**Tidak masuk**

- Tanda tangan elektronik tersertifikasi (PSrE/BSrE), stempel waktu RFC 3161, CRL/OCSP, dan LTV.
- Beberapa penanda tangan pada satu PDF (misalnya dokter lalu pasien). PDF yang sudah bertanda tangan tidak bisa ditandatangani lagi di MVP.
- Menandatangani file selain PDF, dan penandatanganan oleh peminta berbagi.

**User stories**

1. Sebagai dokter perujuk, saya ingin menandatangani surat rujukan di SiArsip, agar dokter penerima yakin surat itu dari saya.
2. Sebagai dokter penerima, saya ingin SiArsip memberi tahu apakah PDF yang saya terima sah, diubah, atau bukan dari pengirim yang diklaim.
3. Sebagai pengguna baru, saya ingin pasangan kunci dibuat otomatis saat pertama menandatangani tanpa perlu paham kriptografi.
4. Sebagai bagian rekam medis rumah sakit lain, saya ingin memeriksa tanda tangan di Adobe Acrobat Reader tanpa akun SiArsip.
5. Sebagai pemilik kunci, saya ingin mencabut kunci jika PIN bocor, agar tanda tangan baru atas nama saya tidak bisa dibuat.

## Alur tanda tangan dan verifikasi

Tanda tangan dibuat atas PDF polos (sebelum dienkripsi untuk disimpan), lalu hasilnya dienkripsi lagi seperti file biasa. Yang ditandatangani adalah seluruh byte PDF kecuali isi tanda tangan itu sendiri, ditambahkan sebagai pembaruan inkremental sehingga byte asli tidak berubah.

&#91;embedded content: struktur PDF bertanda tangan · ByteRange dan /Contents\]

Dua rentang oranye di-hash dan hasilnya masuk ke CMS sebagai messageDigest; CMS itu sendiri ditulis ke celah /Contents yang tidak ikut di-hash. Byte yang muncul setelah %%EOF ini berarti PDF diubah setelah ditandatangani.

**Menandatangani (server, satu request)**

1. Pemilik memilih PDF miliknya, melihat pratinjau, mengisi alasan (opsional) dan PIN tanda tangan. Jika belum punya kunci, layar “Buat kunci tanda tangan” muncul lebih dulu (TT-01).
2. Server mendekripsi PDF dengan DEK seperti unduhan biasa dan mencocokkan SHA-256 dengan `sha256_plain`.
3. Server membuka kunci privat: Argon2id(PIN, salt) menjadi KEK, lalu AES-256-GCM membuka kunci privat terenkripsi. Tag GCM gagal berarti PIN salah.
4. Server menambahkan pembaruan inkremental: field tanda tangan, kotak tampak, dan kamus /Sig dengan /ByteRange placeholder dan /Contents berisi 8.192 byte nol (16.384 karakter hex).
5. Server menghitung offset /Contents, mengisi /ByteRange \[0, a, b, c\] dengan lebar tetap agar offset tidak bergeser, lalu menghitung SHA-256 dari dua rentang byte itu.
6. Server menyusun atribut bertanda tangan (contentType, signingTime, messageDigest = hash langkah 5, signingCertificateV2), meng-encode-nya sebagai DER SET, lalu meng-hash-nya.
7. Fungsi tanda tangan buatan sendiri: EMSA-PKCS1-v1\_5(hash) lalu s = m^d mod n dengan blinding (detail di Desain kriptografi). Server memverifikasi s dengan kunci publik sebelum dipakai.
8. Server merakit SignedData (sertifikat pengguna + sertifikat CA + SignerInfo), meng-hex-nya, dan menulisnya ke /Contents tanpa mengubah panjang file.
9. Server menjalankan verifikasi penuh atas PDF hasil (langkah verifikasi di bawah). Hanya jika sah: enkripsi dengan DEK baru, simpan sebagai file baru, catat di `document_signatures` dan log. Kunci privat dan PIN dihapus dari memori.

**Memverifikasi (SiArsip)**

1. Temukan setiap kamus /Sig. Tolak jika /ByteRange tidak berbentuk \[0, a, b, c\], rentang tumpang tindih, atau celah \[a, b) tidak tepat berisi string hex /Contents milik kamus itu.
2. Hitung SHA-256 atas byte \[0, a) dan \[b, b+c). Jika b+c lebih kecil dari panjang file, ada byte yang ditambahkan setelah tanda tangan: status “Diubah setelah ditandatangani”.
3. Parse CMS dari /Contents (buang nol pengisi). Bandingkan atribut messageDigest dengan hash langkah 2 (waktu konstan). Beda berarti “Tidak sah: isi berubah”.
4. Encode ulang atribut bertanda tangan sebagai DER SET, hash, lalu verifikasi RSA buatan sendiri: m = s^e mod n, bandingkan seluruh blok encoding dengan yang diharapkan.
5. Verifikasi sertifikat penanda tangan dengan kunci publik SiArsip Root CA memakai fungsi verifikasi yang sama, dan cek masa berlakunya pada waktu tanda tangan.
6. Cocokkan sidik jari kunci dengan tabel `signing_keys`: kunci milik akun siapa, dan apakah dicabut sebelum waktu tanda tangan yang tercatat server.
7. Tampilkan satu dari tujuh status (TT-07) beserta nama penanda tangan, waktu, alasan, dan sidik jari. Setiap error parse berakhir “Tidak sah”, tidak pernah “Sah”.

## Kebutuhan fungsional

Penomoran melanjutkan F-01 sampai F-10 (Tugas 1) dan S-01 sampai S-11 (Tugas 2), dengan awalan TT untuk tanda tangan.

| ID | Kebutuhan | Kriteria diterima |
| --- | --- | --- |
| TT-01 | Bangkitkan pasangan kunci jika belum ada | Saat pertama menandatangani, pengguna membuat PIN tanda tangan (min. 8 karakter, beda dari password login). Server membangkitkan RSA-3072 (e = 65537), menyimpan kunci privat terenkripsi, dan menampilkan sidik jari kunci publik |
| TT-02 | Sertifikat pengguna | Sertifikat X.509 v3 berisi nama dan email akun, keyUsage digitalSignature + nonRepudiation, berlaku 2 tahun, ditandatangani SiArsip Root CA dengan fungsi tanda tangan buatan sendiri |
| TT-03 | Tandatangani PDF | Hanya pemilik file, hanya PDF (cek magic bytes `%PDF-`), bukan PDF terproteksi password, belum bertanda tangan. Layar konfirmasi menampilkan nama file, jumlah halaman, dan pratinjau halaman pertama |
| TT-04 | Tanda tangan tertanam | Hasil berupa PDF dengan pembaruan inkremental berisi /Sig, /SubFilter /adbe.pkcs7.detached, dan kotak tampak di halaman terakhir (nama, waktu, alasan, sidik jari singkat). Byte PDF asli tetap utuh di awal file |
| TT-05 | Simpan hasil | Hasil disimpan sebagai file baru (kategori sama, DEK baru, cipher sama dengan file asal) dengan tautan ke file asal. File asal tidak diubah |
| TT-06 | Verifikasi file tersimpan dan file bersama | Daftar file menampilkan lencana status untuk setiap PDF bertanda tangan; peminta Tugas 2 melihat lencana yang sama pada file bersama |
| TT-07 | Status verifikasi | Tepat satu dari: Sah; Sah, kunci sudah dicabut setelah ditandatangani; Diubah setelah ditandatangani; Tidak sah (isi berubah atau tanda tangan salah); Penanda tangan tidak dikenal (bukan dari SiArsip Root CA); Tidak bertanda tangan; Rusak/tidak bisa dibaca |
| TT-08 | Verifikasi PDF unggahan | Pengguna login bisa mengunggah PDF (maks 100 MB) hanya untuk diperiksa; file tidak disimpan, hanya hasil yang dicatat di log |
| TT-09 | Batas percobaan PIN | 5 PIN salah berturut-turut mengunci penandatanganan 15 menit; pemilik melihat percobaan gagal di log |
| TT-10 | Cabut dan ganti kunci | Pemilik bisa mencabut kunci (wajib PIN atau password login jika PIN lupa). Kunci privat terenkripsi dihapus; kunci publik dan sertifikat tetap disimpan agar tanda tangan lama tetap bisa diverifikasi. Penandatanganan berikutnya membuat kunci baru |
| TT-11 | Sertifikat CA untuk pihak ketiga | Halaman “Verifikasi di Adobe Reader” menyediakan unduhan `siarsip-root-ca.pem`, sidik jari SHA-256-nya, dan langkah impor. Tanda tangan dinyatakan “valid” oleh Adobe Acrobat Reader setelah CA dipercaya |
| TT-12 | Log aktivitas | Pembuatan kunci, penandatanganan, PIN salah, verifikasi, dan pencabutan kunci tercatat tanpa nama pasien atau isi file |

## Desain kriptografi

Skemanya RSASSA-PKCS1-v1\_5 dengan SHA-256 dan kunci RSA-3072, dibungkus format CMS yang dikenali pembaca PDF. Library hanya membangkitkan kunci, menghitung hash, mengenkripsi kunci tersimpan, membaca/menulis PDF, dan meng-encode DER; semua langkah yang membuat dan memeriksa tanda tangan ditulis sendiri di modul `signing/`.

**Hierarki kunci setelah Tugas 3**

1. SiArsip Root CA: pasangan RSA-3072 dibuat sekali oleh skrip setup. Kunci privatnya disimpan di file terpisah, dienkripsi MASTER\_KEY; sertifikatnya (berlaku 10 tahun, basicConstraints CA:TRUE) boleh diunduh siapa saja.
2. Kunci tanda tangan pengguna: satu pasangan RSA-3072 aktif per akun. Kunci privat (PKCS#8 DER) dienkripsi dua lapis: dalam dengan KEK = Argon2id(PIN, salt 16 byte; t = 3, m = 64 MiB, p = 4), luar dengan MASTER\_KEY. Keduanya AES-256-GCM dengan AAD = user\_id + key\_id.
3. Kunci Tugas 2 (RSA-OAEP per permintaan di browser) dan DEK file tidak berubah dan tidak pernah dipakai untuk tanda tangan.

**Fungsi tanda tangan buatan sendiri.** Untuk k = 384 byte (3072 bit), H = SHA-256(DER atribut bertanda tangan):

```latex
EM = \texttt{0x00}\,\|\,\texttt{0x01}\,\|\,\underbrace{\texttt{0xFF}\cdots\texttt{0xFF}}_{330\text{ byte}}\,\|\,\texttt{0x00}\,\|\,\mathrm{DigestInfo}_{\text{SHA-256}}(H)
```

DigestInfo adalah awalan DER tetap 19 byte `30 31 30 0d 06 09 60 86 48 01 65 03 04 02 01 05 00 04 20` lalu 32 byte H. EM diubah menjadi bilangan m (big-endian), lalu ditandatangani dengan blinding agar waktu eksekusi tidak bergantung pada d:

```latex
m' = m \cdot r^{e} \bmod n, \qquad s' = (m')^{d} \bmod n, \qquad s = s' \cdot r^{-1} \bmod n
```

r acak dari `secrets` dengan gcd(r, n) = 1; pangkat memakai `pow()` bawaan Python. Verifikasi: tolak jika panjang s bukan k byte atau s ≥ n, hitung m = s^e mod n, ubah ke k byte, lalu bandingkan seluruhnya dengan EM yang dibangun ulang dari H memakai `hmac.compare_digest`. Blok EM tidak pernah di-parse.

Fungsi yang sama dipakai untuk tiga hal: menandatangani PDF, menandatangani sertifikat pengguna oleh Root CA (TBSCertificate dirakit dengan asn1crypto lalu ditandatangani fungsi ini), dan memverifikasi keduanya.

**Batas library**

| Library | Dipakai untuk | Ditulis sendiri |
| --- | --- | --- |
| `cryptography` | `rsa.generate_private_key`, SHA-256, AES-256-GCM, serialisasi PKCS#8 | Tidak memakai `private_key.sign()` atau `public_key.verify()` |
| `argon2-cffi` | `hash_secret_raw` (Argon2id) untuk KEK dari PIN | Penanganan percobaan PIN dan penguncian |
| `pypdf` | Membaca struktur PDF dan menulis pembaruan inkremental (field, widget, kamus /Sig dengan placeholder) | Perhitungan offset, pengisian /ByteRange dan /Contents, pemeriksaan celah dan cakupan |
| `asn1crypto` | Encode/decode DER (SignedData, sertifikat) | Isi setiap struktur: atribut, SignerInfo, TBSCertificate, dan urutan pemeriksaan |
| Python bawaan | `pow`, `secrets`, `hmac.compare_digest` | EMSA-PKCS1-v1\_5, blinding, sign, verify, verifikasi rantai |

**Keputusan dan justifikasinya**

| Keputusan | Pilihan | Alternatif yang ditolak | Alasan |
| --- | --- | --- | --- |
| Skema tanda tangan | RSASSA-PKCS1-v1\_5, SHA-256 | RSASSA-PSS; ECDSA P-256 | Deterministik dan diverifikasi dengan membandingkan blok penuh, sehingga implementasi sendiri paling kecil peluang salahnya. Didukung semua pembaca PDF untuk adbe.pkcs7.detached. ECDSA butuh aritmetika kurva buatan sendiri dan bocor kunci jika nonce terulang. PSS lebih kuat secara teori, dicatat sebagai pengembangan |
| Panjang kunci | RSA-3072, e = 65537 | RSA-2048 | Setara keamanan 128-bit (NIST SP 800-57), sama dengan Tugas 2. e = 65537 menutup celah e = 3 |
| Kunci terpisah dari Tugas 2 | Pasangan khusus tanda tangan, jangka panjang per orang | Memakai ulang kunci RSA-OAEP Tugas 2 | Satu kunci untuk enkripsi dan tanda tangan membuka serangan lintas fungsi. Kunci Tugas 2 dibuat per permintaan dan dibuang; tanda tangan butuh identitas tetap |
| Tempat kunci privat dan proses tanda tangan | Server, kunci privat dienkripsi PIN + MASTER\_KEY, dibuka hanya selama satu request | Browser (WebCrypto); server dengan MASTER\_KEY saja | PDF polos hanya ada di server sejak Tugas 1. Kunci WebCrypto non-extractable hanya bisa dipakai lewat `crypto.subtle.sign`, yang berarti logika tanda tangan dari library. MASTER\_KEY saja berarti admin bisa menandatangani atas nama siapa pun |
| Pemicu tanda tangan | PIN tanda tangan terpisah dari password | Cukup sesi login | JWT yang dicuri tidak cukup untuk menandatangani. Memasukkan PIN menjadi tindakan sadar, seperti PIN tanda tangan elektronik di PSrE |
| Turunan kunci dari PIN | Argon2id, parameter di atas | PBKDF2 | Memory-hard sehingga tebakan PIN dengan GPU mahal; argon2-cffi sudah dipakai untuk password |
| Format di dalam PDF | CMS SignedData detached, /SubFilter /adbe.pkcs7.detached | Tanda tangan di metadata XMP atau /Info; ETSI.CAdES.detached | Metadata kustom tidak dikenali pembaca PDF dan mudah terhapus saat disimpan ulang. CAdES/PAdES butuh atribut tambahan; bisa jadi pengembangan |
| Cakupan yang di-hash | Seluruh byte kecuali /Contents (ByteRange), pembaruan inkremental | Hash teks atau halaman hasil ekstraksi | Ekstraksi teks melewatkan gambar dan tata letak. Pembaruan inkremental menjaga byte asli sesuai ISO 32000 |
| Urutan dengan enkripsi | Tanda tangan atas PDF polos, lalu dienkripsi untuk disimpan | Menandatangani ciphertext | Verifikator di luar SiArsip hanya melihat PDF polos; ciphertext berubah setiap kali dienkripsi ulang |
| Penyimpanan hasil | File baru dengan DEK baru, tautan ke file asal | Menimpa file asal | File asal tetap untuk audit; DEK dan nonce baru menghindari pemakaian ulang nonce GCM |
| Identitas penanda tangan | Sertifikat per pengguna dari SiArsip Root CA | Sertifikat self-signed per pengguna | Pihak ketiga cukup mempercayai satu root sekali, bukan sertifikat setiap dokter. CA mengikat kunci ke email akun |
| Pemeriksaan padding | Bandingkan seluruh EM | Parse EM lalu ambil hash | Parser longgar bisa ditipu tanda tangan palsu (Bleichenbacher 2006) |
| Blinding | Ya | `pow(m, d, n)` langsung | `pow` Python tidak berwaktu konstan; blinding memutus hubungan waktu dengan d (serangan timing Kocher 1996) |
| Ukuran /Contents | Tetap 8.192 byte | Dihitung setelah tanda tangan | CMS dengan dua sertifikat RSA-3072 sekitar 3 KB. Ukuran tetap membuat ByteRange bisa dihitung sebelum tanda tangan dalam satu kali tulis |

## Model data dan endpoint API

Dua tabel baru, satu kolom baru di `files`, dan lima aksi log baru. Tabel `users`, `patients`, dan tabel Tugas 2 tidak berubah.

**Perubahan tabel**

| Tabel | Kolom | Catatan |
| --- | --- | --- |
| signing\_keys (baru) | id, user\_id, public\_key\_spki, certificate\_der, fingerprint\_sha256, private\_key\_encrypted, kdf\_salt, kdf\_params, failed\_attempts, locked\_until, status (active, revoked), created\_at, revoked\_at | Indeks unik parsial: satu baris `active` per user\_id. private\_key\_encrypted dikosongkan saat dicabut; kunci publik dan sertifikat tetap |
| document\_signatures (baru) | id, signed\_file\_id, source\_file\_id, signing\_key\_id, byte\_range, document\_digest, signed\_at (waktu server), reason\_encrypted | Catatan server yang dipakai TT-07 untuk menilai tanda tangan terhadap waktu pencabutan; alasan dienkripsi MASTER\_KEY karena bisa menyebut diagnosis |
| files (kolom baru) | signed\_from\_file\_id (nullable, FK ke files.id) | Menandai salinan bertanda tangan; kategori, pdp\_class, dan format SIA1 tetap |

**Aksi log baru** (enum `ActivityAction`): `sign_keygen`, `sign_document`, `sign_pin_failed`, `sign_verify`, `sign_key_revoke`. Isi log tetap tanpa nama pasien atau isi file.

**Endpoint baru**

| Metode | Path | Fungsi |
| --- | --- | --- |
| GET | /signing/key | Status kunci milik pemanggil: ada/tidak, sidik jari, sertifikat, terkunci sampai kapan |
| POST | /signing/key | Body: pin. Bangkitkan pasangan kunci dan sertifikat; 409 jika sudah ada kunci aktif |
| POST | /signing/key/revoke | Body: pin atau password. Cabut kunci aktif |
| POST | /files/{id}/sign | Body: pin, reason (opsional, maks 200 karakter). Mengembalikan file baru bertanda tangan dan hasil verifikasinya. 404 jika bukan pemilik (aturan F-07), 422 jika bukan PDF atau sudah bertanda tangan, 423 jika terkunci |
| GET | /files/{id}/signature | Hasil verifikasi file tersimpan (status TT-07, penanda tangan, waktu, alasan, sidik jari) |
| POST | /share-grants/{id}/files/{file\_id}/signature | Body: share\_key (seperti unduhan Tugas 2). Hasil verifikasi untuk file bersama |
| POST | /signatures/verify | Multipart PDF (maks 100 MB). Verifikasi tanpa menyimpan file |
| GET | /signing/ca.pem | Sertifikat SiArsip Root CA (publik, tanpa login) |

Hasil verifikasi dihitung ulang dari byte PDF setiap kali diminta, tidak di-cache, sehingga pencabutan kunci langsung terlihat.

## Analisis keamanan

Analisis difokuskan pada dua pertanyaan yang paling penting di skenario rujukan: bisakah seseorang membuat PDF yang lolos sebagai “ditandatangani dr. Sari” padahal bukan, dan bisakah isi PDF bertanda tangan diubah tanpa terdeteksi? Penyerang yang dipertimbangkan: orang yang mengedit PDF di perjalanan (WhatsApp, email), pengguna SiArsip lain, pencuri sesi login, dan orang dalam yang membaca database. Desain dinilai aman jika tidak ada satu kebocoran pun yang cukup untuk memalsukan tanda tangan.

**Saat memverifikasi (serangan pada PDF)**

| Apa yang bisa salah | Dampak tanpa mitigasi | Penanganan di desain ini | Sisa risiko |
| --- | --- | --- | --- |
| Satu byte di dalam ByteRange diubah (dosis, diagnosis, nama) | PDF palsu tampak sah | messageDigest tidak cocok, status “Tidak sah: isi berubah” | Tidak ada |
| Konten baru ditambahkan setelah tanda tangan lewat pembaruan inkremental (incremental saving attack) | Pembaca menampilkan isi baru dengan lencana sah | b + c dibandingkan dengan panjang file; ada byte tambahan berarti “Diubah setelah ditandatangani”, tidak pernah “Sah” | Perubahan wajar setelah tanda tangan (misalnya anotasi) juga ditandai; diterima di MVP |
| ByteRange dimanipulasi agar /Contents menunjuk ke lokasi lain (signature wrapping) | Konten yang ditampilkan tidak ikut di-hash | Wajib \[0, a, b, c\], tanpa tumpang tindih, dan celah tepat berisi string /Contents milik kamus /Sig itu | Tidak ada |
| /Contents kosong, /ByteRange hilang, atau CMS rusak (universal signature forgery) | Verifikator yang lalai menganggap sah | Fail closed: setiap error parse atau field hilang berakhir “Tidak sah” atau “Rusak” | Tidak ada |
| Tanda tangan palsu untuk parser padding yang longgar (Bleichenbacher 2006) | Pemalsuan tanpa kunci privat | EM dibangun ulang dan dibandingkan utuh; e = 65537 | Tidak ada |
| Blok CMS dari PDF lain yang sah dipindahkan ke PDF ini | Tanda tangan lama menempel di dokumen baru | messageDigest mengikat hash dokumen ini | Tidak ada |
| Penyerang membuat kunci sendiri dengan sertifikat bernama “dr. Sari” | Identitas palsu | Sertifikat harus berantai ke SiArsip Root CA dan sidik jarinya ada di `signing_keys` akun dr. Sari | Di Adobe Reader, aman hanya jika pengguna memercayai SiArsip Root CA, bukan sertifikat sembarang |
| PDF jahat diunggah ke /signatures/verify (bom kompresi, struktur melingkar) | Server hang atau kehabisan memori | Batas 100 MB, batas waktu parse 10 detik, mode strict pypdf | Bug parser pypdf yang belum diketahui |

**Saat menandatangani (serangan pada kunci)**

| Apa yang bisa salah | Dampak tanpa mitigasi | Penanganan di desain ini | Sisa risiko |
| --- | --- | --- | --- |
| Sesi login (JWT) dicuri | Penyerang menandatangani atas nama korban | Wajib PIN tanda tangan; 5 salah mengunci 15 menit | Jika PIN juga bocor; korban bisa mencabut kunci |
| Database bocor | Kunci privat terbaca | Terenkripsi dua lapis (PIN dan MASTER\_KEY) | Jika MASTER\_KEY ikut bocor, PIN lemah bisa ditebak offline; Argon2id membuat tiap tebakan butuh 64 MiB memori |
| Server berjalan dikuasai penyerang atau admin jahat | PIN dan kunci privat dibaca saat menandatangani | Kunci hanya didekripsi selama satu request, lalu dihapus dari memori; log mencatat setiap penandatanganan | Tidak bisa ditutup tanpa tanda tangan di perangkat pengguna (kartu pintar/HSM); dicatat sebagai batasan |
| Kunci privat Root CA bocor | Penyerang menerbitkan sertifikat atas nama siapa pun | Kunci CA terenkripsi MASTER\_KEY, dipakai hanya saat membuat kunci pengguna; verifikasi SiArsip juga mencocokkan `signing_keys` sehingga sertifikat palsu tetap ditolak di aplikasi | Pembaca pihak ketiga akan menerima sertifikat palsu itu |
| Serangan waktu pada eksponensiasi RSA | Bit d bocor dari waktu respons | Blinding dengan r acak per tanda tangan | Rendah |
| Bug atau fault saat menandatangani | Tanda tangan salah tersimpan | Verifikasi s dan verifikasi penuh PDF sebelum disimpan | Tidak ada |
| Pemilik menandatangani PDF yang salah | Dokumen keliru tampak sah | Layar konfirmasi dengan pratinjau; file asal tetap utuh | Tanda tangan tidak bisa ditarik dari salinan yang sudah dibagikan |
| Waktu server diubah untuk memundurkan tanggal | Tanda tangan tampak dibuat sebelum kunci dicabut | `signed_at` dari server tercatat di database dan log | Tanpa stempel waktu RFC 3161, pihak ketiga hanya melihat waktu yang diklaim |
| Kunci dicurigai bocor | Tanda tangan baru dipalsukan | Pencabutan langsung terlihat di verifikasi SiArsip | Adobe Reader tidak tahu pencabutan karena tidak ada CRL/OCSP |

**Kesimpulan.** Memalsukan tanda tangan butuh kunci privat, dan kunci itu hanya terbuka dengan PIN dan MASTER\_KEY bersamaan. Mengubah PDF bertanda tangan selalu terdeteksi oleh SiArsip, termasuk tiga kelas serangan PDF yang terkenal (incremental saving, signature wrapping, universal forgery). Risiko terbesar yang tersisa ada di server yang sedang berjalan, karena kunci didekripsi di sana; ini harga dari menyimpan PDF polos hanya di server, keputusan yang sama sejak Tugas 1.

## Rencana uji

Setiap fungsi buatan sendiri diuji terhadap implementasi library sebagai pembanding (hanya di test, tidak di kode aplikasi), lalu PDF hasil diuji di pembaca pihak ketiga.

**Unit test (pytest)**

| Uji | Hasil yang diharapkan |
| --- | --- |
| `sign()` buatan sendiri vs `private_key.sign(PKCS1v15, SHA256)` dari cryptography untuk 50 pesan acak | Byte identik (PKCS#1 v1.5 deterministik) |
| Tanda tangan buatan sendiri diverifikasi `public_key.verify()` dan sebaliknya | Lolos dua arah |
| `verify()` dengan 1 bit s dibalik, s ≥ n, panjang s salah, EM dengan sampah setelah hash | Semua ditolak |
| Blinding: tanda tangan sama dengan dan tanpa blinding | Byte identik |
| PIN salah 5 kali | Kunci terkunci, status 423, log `sign_pin_failed` 5 baris |
| AAD: kunci privat terenkripsi milik user A dipindah ke baris user B | Dekripsi gagal |

**Uji PDF (dokumen contoh: surat rujukan 2 halaman dan informed consent hasil scan)**

| Kasus | Status yang diharapkan di SiArsip |
| --- | --- |
| PDF baru ditandatangani | Sah |
| Satu byte di tengah ByteRange diubah dengan hex editor | Tidak sah: isi berubah |
| Halaman ditambahkan lewat pembaruan inkremental (pypdf append) | Diubah setelah ditandatangani |
| ByteRange diubah agar celah bergeser | Rusak |
| PDF ditandatangani kunci self-signed dengan nama yang sama | Penanda tangan tidak dikenal |
| Kunci dicabut setelah tanda tangan | Sah, kunci sudah dicabut setelah ditandatangani |
| PDF tanpa tanda tangan; file bukan PDF berekstensi .pdf | Tidak bertanda tangan; ditolak 422 |
| Unduhan file bertanda tangan | SHA-256 sama dengan `sha256_plain`, tanda tangan tetap sah setelah enkripsi dan dekripsi |

**Pembaca pihak ketiga (nilai tambahan)**

| Alat | Langkah | Hasil yang diharapkan |
| --- | --- | --- |
| Adobe Acrobat Reader (Windows/macOS) | Edit → Preferences → Signatures → Identities & Trusted Certificates → impor `siarsip-root-ca.pem`, centang “Use this certificate as a trusted root” | Sebelum impor: “validity unknown” tetapi dokumen tidak diubah. Sesudah impor: “Signature is valid”. Setelah diedit: tanda tangan tidak sah |
| `pdfsig` (poppler-utils) | `pdfsig surat.pdf` dengan sertifikat CA di database NSS | “Signature is Valid” dan “Certificate is Trusted” |
| pyHanko CLI (hanya alat uji) | `pyhanko sign validate --trust siarsip-root-ca.pem surat.pdf` | Valid dan intact |

Tangkapan layar Adobe Reader sebelum dan sesudah impor CA, serta sesudah PDF diedit, dimasukkan ke laporan sebagai bukti nilai tambahan. Perintah dan menu di atas perlu dicek ulang pada versi yang dipakai.

## Batasan, pertanyaan terbuka, dan pembagian kerja

**Batasan yang disadari**

- Kunci privat didekripsi di server saat menandatangani, sehingga server yang dikuasai penyerang bisa menandatangani; konsisten dengan keputusan Tugas 1 bahwa PDF polos hanya ada di server.
- Tanda tangan termasuk tidak tersertifikasi menurut PP 71/2019 karena memakai CA internal, bukan PSrE.
- Tanpa stempel waktu RFC 3161 dan CRL/OCSP, pembaca pihak ketiga tidak tahu waktu tanda tangan yang terpercaya atau status pencabutan kunci.
- Satu penanda tangan per PDF.

**Pertanyaan terbuka untuk dosen**

- Apakah asn1crypto (encode DER) dan penulis pembaruan inkremental pypdf termasuk “library untuk membaca dan menulis PDF” yang diizinkan, selama ByteRange, atribut, padding, dan eksponensiasi RSA ditulis sendiri?
- Apakah memakai `cryptography` sebagai pembanding di unit test diperbolehkan, mengingat kode aplikasi tidak memanggil fungsi sign/verify-nya?

**Pembagian kerja (4 orang, 2 hari)**

| Anggota | Tanggung jawab |
| --- | --- |
| Anggota 1 | Modul `signing/rsa.py`: EMSA-PKCS1-v1\_5, blinding, sign, verify, unit test pembanding dengan cryptography |
| Anggota 2 | Modul `signing/pdf.py` dan `signing/cms.py`: placeholder pembaruan inkremental, ByteRange, SignedData, verifikasi PDF dan uji serangan PDF |
| Anggota 3 | Backend: tabel `signing_keys` dan `document_signatures`, migrasi, endpoint, PIN + Argon2id, Root CA dan penerbitan sertifikat, log |
| Anggota 4 | Frontend: layar buat kunci, konfirmasi tanda tangan, lencana status, halaman verifikasi unggahan dan unduhan CA; uji Adobe Reader dan pdfsig; laporan |

**Pemetaan ke laporan 2 halaman.** “Mengapa tanda tangan digital dibutuhkan, siapa menandatangani dan memverifikasi apa” diambil dari Skenario dan tabel perannya; “justifikasi keputusan desain” dari tabel Keputusan dan justifikasinya (pilih 5 sampai 6 baris: skema, tempat kunci, PIN, format CMS, ByteRange, Root CA); “analisis desain” dari dua tabel Analisis keamanan beserta kesimpulannya.

Commit per fitur kecil (rsa, cms, pdf, endpoint, UI) agar riwayatnya bermakna. Simpan tautan dan tangkapan layar percakapan AI, dan verifikasi setiap klaim di dokumen ini sebelum masuk laporan, terutama pasal UU ITE dan PP 71/2019, angka NIST, perkiraan ukuran CMS, dan menu Adobe Reader.
