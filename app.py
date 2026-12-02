
import os
import sys
import threading
import webbrowser
from datetime import date

import mysql.connector
from flask import Flask, render_template, request, redirect, url_for, flash, abort


# Konfigurasi aplikasi
base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))

app = Flask(
    __name__,
    template_folder=os.path.join(base, "templates"),
    static_folder=os.path.join(base, "static"),
)

app.secret_key = "kosfinder-prototype"
print("DAFTAR ROUTE:", app.url_map)


# Koneksi database
def get_db():
    return mysql.connector.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        user=os.environ.get("DB_USER", "root"),
        password=os.environ.get("DB_PASSWORD", ""),
        database=os.environ.get("DB_NAME", "kosfinder"),
        port=int(os.environ.get("DB_PORT", 3306))
    )

# Mengambil seluruh data kamar
def ambil_kamar():
    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute("SELECT * FROM rooms ORDER BY id")
        return cursor.fetchall()
    finally:
        cursor.close()
        db.close()


# Mengambil satu kamar berdasarkan ID
def cari_kamar(kamar_id):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute(
            "SELECT * FROM rooms WHERE id = %s",
            (kamar_id,)
        )
        return cursor.fetchone()
    finally:
        cursor.close()
        db.close()


# Menghitung tanggal selesai sewa tahunan
def tambah_tahun(tanggal, jumlah_tahun):
    tahun_baru = tanggal.year + jumlah_tahun

    try:
        return tanggal.replace(year=tahun_baru)
    except ValueError:
        return tanggal.replace(year=tahun_baru, day=28)


# Membuat kode booking
def buat_kode():
    hari_ini = date.today().strftime("%Y%m%d")

    db = get_db()
    cursor = db.cursor()

    try:
        cursor.execute(
            "SELECT COUNT(*) FROM bookings WHERE kode_booking LIKE %s",
            (f"KS-{hari_ini}-%",)
        )

        urut = cursor.fetchone()[0] + 1
        return f"KS-{hari_ini}-{urut:03d}"

    finally:
        cursor.close()
        db.close()


# Halaman katalog kamar
@app.route("/")
def katalog():
    status = request.args.get("status", "")
    hasil = ambil_kamar()

    if status in ("Tersedia", "Dipesan", "Dihuni", "Perbaikan"):
        hasil = [k for k in hasil if k["status"] == status]
    else:
        status = ""

    return render_template(
        "katalog.html",
        kamar=hasil,
        f={"status": status}
    )


# Halaman detail kamar
@app.route("/kamar/<int:kamar_id>")
def detail(kamar_id):
    k = cari_kamar(kamar_id)

    if not k:
        abort(404)

    return render_template("detail.html", k=k)


# Halaman pengajuan pemesanan
@app.route("/kamar/<int:kamar_id>/ajukan", methods=["GET", "POST"])
def ajukan(kamar_id):
    k = cari_kamar(kamar_id)
    today = date.today().isoformat()

    if not k:
        abort(404)

    if k["status"] != "Tersedia":
        flash("Kamar tidak tersedia untuk diajukan.", "danger")
        return redirect(url_for("detail", kamar_id=kamar_id))

    if request.method == "POST":
        nama = request.form.get("nama", "").strip()
        mulai_str = request.form.get("mulai", "").strip()
        durasi_str = request.form.get("durasi", "").strip()
        metode = request.form.get("metode", "").lower()

        form = {
            "nama": nama,
            "mulai": mulai_str,
            "durasi": durasi_str,
            "metode": metode
        }

        if not nama:
            flash("Nama wajib diisi.", "danger")
            return render_template(
                "ajukan.html", k=k, form=form, today=today
            )

        if len(nama) > 100:
            flash("Nama maksimal 100 karakter.", "danger")
            return render_template(
                "ajukan.html", k=k, form=form, today=today
            )

        try:
            mulai = date.fromisoformat(mulai_str)
        except ValueError:
            flash("Tanggal mulai tidak valid.", "danger")
            return render_template(
                "ajukan.html", k=k, form=form, today=today
            )

        if mulai < date.today():
            flash("Tanggal mulai tidak boleh sebelum hari ini.", "danger")
            return render_template(
                "ajukan.html", k=k, form=form, today=today
            )

        if not durasi_str.isdigit() or int(durasi_str) < 1:
            flash("Durasi sewa minimal 1 tahun.", "danger")
            return render_template(
                "ajukan.html", k=k, form=form, today=today
            )

        if metode not in ("tunai", "transfer"):
            flash("Pilih metode pembayaran.", "danger")
            return render_template(
                "ajukan.html", k=k, form=form, today=today
            )

        durasi = int(durasi_str)
        metode_db = "Tunai" if metode == "tunai" else "Transfer"
        tanggal_selesai = tambah_tahun(mulai, durasi)
        kode = buat_kode()

        db = get_db()
        cursor = db.cursor()

        try:
            # Memeriksa bentrok periode sewa
            cursor.execute("""
                SELECT id
                FROM bookings
                WHERE room_id = %s
                AND status IN ('Menunggu', 'Disetujui')
                AND tanggal_mulai < %s
                AND DATE_ADD(tanggal_mulai, INTERVAL durasi YEAR) > %s
                LIMIT 1
            """, (
                kamar_id,
                tanggal_selesai,
                mulai
            ))

            if cursor.fetchone():
                flash(
                    "Periode sewa kamar bertabrakan dengan pemesanan lain.",
                    "danger"
                )
                return render_template(
                    "ajukan.html", k=k, form=form, today=today
                )

            # Menyimpan pengajuan ke database
            cursor.execute("""
                INSERT INTO bookings
                (
                    kode_booking,
                    nama,
                    user_id,
                    room_id,
                    tanggal_mulai,
                    durasi,
                    metode_pembayaran,
                    status
                )
                VALUES (%s, %s, NULL, %s, %s, %s, %s, 'Menunggu')
            """, (
                kode,
                nama,
                kamar_id,
                mulai,
                durasi,
                metode_db
            ))

            db.commit()

        except Exception:
            db.rollback()
            raise

        finally:
            cursor.close()
            db.close()

        return redirect(url_for("hasil", kode=kode))

    # Tampilan awal formulir
    return render_template(
        "ajukan.html",
        k=k,
        today=today,
        form={
            "nama": "",
            "mulai": "",
            "durasi": "1",
            "metode": ""
        }
    )


# Halaman hasil pengajuan
@app.route("/booking/<kode>")
def hasil(kode):
    db = get_db()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                b.kode_booking AS kode,
                b.nama,
                b.room_id AS kamar_id,
                b.tanggal_mulai AS mulai,
                b.durasi,
                b.metode_pembayaran AS metode,
                b.status,
                r.nomor
            FROM bookings b
            JOIN rooms r ON b.room_id = r.id
            WHERE b.kode_booking = %s
        """, (kode,))

        b = cursor.fetchone()

    finally:
        cursor.close()
        db.close()

    if not b:
        abort(404)

    b["selesai"] = tambah_tahun(b["mulai"], b["durasi"])
    k = cari_kamar(b["kamar_id"])

    return render_template("hasil.html", b=b, k=k)


# Menjalankan aplikasi
if __name__ == "__main__":
    threading.Timer(
        1.0,
        lambda: webbrowser.open("http://127.0.0.1:5000")
    ).start()

    app.run(host="127.0.0.1", port=5000, debug=False)
