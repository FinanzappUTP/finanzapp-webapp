"""FinanzApp - WebApp (Flask).

Maneja la interfaz, los usuarios y la autenticación (PostgreSQL webapp-db).
Los movimientos los consume de la API por la red interna de Docker.
"""
import os
import time
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import requests
from flask import Flask, abort, flash, redirect, render_template, request, url_for
from flask_login import (LoginManager, UserMixin, current_user, login_required,
                         login_user, logout_user)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.login_message = "Inicia sesión para continuar."
login_manager.login_message_category = "warning"

API_URL = os.getenv("API_URL", "http://api:8000")
API_KEY = os.getenv("API_KEY", "cambia-esta-clave")


# ----------------------------- Modelo -----------------------------
class Usuario(UserMixin, db.Model):
    __tablename__ = "usuarios"
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(80), nullable=False)
    correo = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    creado_en = db.Column(db.DateTime, default=datetime.utcnow)


@login_manager.user_loader
def cargar_usuario(user_id):
    return db.session.get(Usuario, int(user_id))


# ----------------------------- Cliente de la API -----------------------------
class ErrorAPI(Exception):
    pass


def api(metodo, ruta, **kwargs):
    """Llama a la API. El usuario_id sale SIEMPRE de la sesión (current_user),
    nunca de un formulario ni de la URL. La API key autentica a la WebApp."""
    cabeceras = {"X-API-Key": API_KEY}
    if current_user.is_authenticated:
        cabeceras["X-Usuario-Id"] = str(current_user.id)
    try:
        r = requests.request(metodo, f"{API_URL}{ruta}", headers=cabeceras, timeout=5, **kwargs)
    except requests.RequestException as e:
        raise ErrorAPI("No se pudo conectar con el servicio de movimientos.") from e
    if r.status_code == 404:
        abort(404)
    if r.status_code >= 400:
        try:
            detalle = r.json().get("detail")
        except ValueError:
            detalle = r.text
        raise ErrorAPI(f"La API respondió {r.status_code}: {detalle}")
    return r.json() if r.content else None


# ----------------------------- Aplicación -----------------------------
def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "cambia-esta-clave-secreta")
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
        "DATABASE_URL", "postgresql+psycopg2://webapp:webapp@webapp-db:5432/finanzapp_web")
    db.init_app(app)
    login_manager.init_app(app)

    with app.app_context():
        for i in range(30):
            try:
                db.session.execute(text("SELECT 1"))
                break
            except OperationalError:
                db.session.rollback()
                print(f"[webapp] Esperando la base de datos ({i + 1}/30)...", flush=True)
                time.sleep(2)
        db.create_all()

    @app.template_filter("dinero")
    def dinero(valor):
        return f"B/. {Decimal(str(valor)):,.2f}"

    # ---------- CU-01 Registrarse ----------
    @app.route("/registro", methods=["GET", "POST"])
    def registro():
        if current_user.is_authenticated:
            return redirect(url_for("movimientos"))
        if request.method == "POST":
            nombre = request.form.get("nombre", "").strip()
            correo = request.form.get("correo", "").strip().lower()
            clave = request.form.get("clave", "")
            confirmar = request.form.get("confirmar", "")
            if not nombre or not correo or not clave:
                flash("Completa todos los campos.", "danger")
            elif len(clave) < 6:
                flash("La contraseña debe tener al menos 6 caracteres.", "danger")
            elif clave != confirmar:
                flash("Las contraseñas no coinciden.", "danger")
            elif Usuario.query.filter_by(correo=correo).first():
                flash("Ya existe una cuenta con ese correo.", "danger")
            else:
                u = Usuario(nombre=nombre, correo=correo, password_hash=generate_password_hash(clave))
                db.session.add(u)
                db.session.commit()
                flash("Cuenta creada. Ya puedes iniciar sesión.", "success")
                return redirect(url_for("login"))
        return render_template("registro.html")

    # ---------- CU-02 Iniciar sesión ----------
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("movimientos"))
        if request.method == "POST":
            correo = request.form.get("correo", "").strip().lower()
            u = Usuario.query.filter_by(correo=correo).first()
            if u and check_password_hash(u.password_hash, request.form.get("clave", "")):
                login_user(u)
                flash(f"Bienvenido, {u.nombre}.", "success")
                return redirect(url_for("panel"))
            flash("Correo o contraseña incorrectos.", "danger")
        return render_template("login.html")

    @app.route("/logout")
    @login_required
    def logout():
        logout_user()
        flash("Sesión cerrada.", "info")
        return redirect(url_for("login"))

    @app.route("/")
    def inicio():
        return redirect(url_for("panel" if current_user.is_authenticated else "login"))

    # ---------- CU-04 Consultar y editar movimientos ----------
    @app.route("/movimientos")
    @login_required
    def movimientos():
        mes = request.args.get("mes") or date.today().strftime("%Y-%m")
        categoria_id = request.args.get("categoria_id", type=int)
        params = {"mes": mes}
        if categoria_id:
            params["categoria_id"] = categoria_id
        try:
            lista = api("GET", "/movimientos", params=params)
            categorias = api("GET", "/categorias")
        except ErrorAPI as e:
            flash(str(e), "danger")
            lista, categorias = [], []
        ingresos = sum(Decimal(str(m["monto"])) for m in lista if m["tipo"] == "ingreso")
        gastos = sum(Decimal(str(m["monto"])) for m in lista if m["tipo"] == "gasto")
        return render_template("movimientos.html", movimientos=lista, categorias=categorias,
                               mes=mes, categoria_id=categoria_id,
                               ingresos=ingresos, gastos=gastos, balance=ingresos - gastos)

    def leer_formulario():
        f = request.form
        try:
            monto = Decimal(f.get("monto", "")).quantize(Decimal("0.01"))
        except InvalidOperation:
            monto = None
        return {
            "tipo": f.get("tipo"),
            "monto": str(monto) if monto is not None else "",
            "categoria_id": f.get("categoria_id", type=int),
            "fecha": f.get("fecha"),
            "descripcion": f.get("descripcion", "").strip() or None,
        }

    def validar(datos):
        if datos["tipo"] not in ("ingreso", "gasto"):
            return "Selecciona el tipo de movimiento."
        if not datos["monto"] or Decimal(datos["monto"]) <= 0:
            return "El monto debe ser un número mayor que cero."
        if not datos["categoria_id"]:
            return "Selecciona una categoría."
        if not datos["fecha"]:
            return "Indica la fecha."
        return None

    # ---------- CU-03 Registrar movimiento ----------
    @app.route("/movimientos/nuevo", methods=["GET", "POST"])
    @login_required
    def nuevo_movimiento():
        try:
            categorias = api("GET", "/categorias")
        except ErrorAPI as e:
            flash(str(e), "danger")
            categorias = []
        datos = {"tipo": "gasto", "fecha": date.today().isoformat()}
        if request.method == "POST":
            datos = leer_formulario()
            error = validar(datos)
            if error:
                flash(error, "danger")
            else:
                try:
                    api("POST", "/movimientos", json=datos)
                    flash("Movimiento registrado.", "success")
                    return redirect(url_for("movimientos", mes=datos["fecha"][:7]))
                except ErrorAPI as e:
                    flash(str(e), "danger")
        return render_template("movimiento_form.html", titulo="Registrar movimiento",
                               datos=datos, categorias=categorias)

    @app.route("/movimientos/<int:mov_id>/editar", methods=["GET", "POST"])
    @login_required
    def editar_movimiento(mov_id):
        try:
            categorias = api("GET", "/categorias")
            datos = api("GET", f"/movimientos/{mov_id}")
        except ErrorAPI as e:
            flash(str(e), "danger")
            return redirect(url_for("movimientos"))
        if request.method == "POST":
            datos = leer_formulario()
            error = validar(datos)
            if error:
                flash(error, "danger")
            else:
                try:
                    api("PUT", f"/movimientos/{mov_id}", json=datos)
                    flash("Movimiento actualizado.", "success")
                    return redirect(url_for("movimientos", mes=datos["fecha"][:7]))
                except ErrorAPI as e:
                    flash(str(e), "danger")
        return render_template("movimiento_form.html", titulo="Editar movimiento",
                               datos=datos, categorias=categorias, mov_id=mov_id)

    @app.route("/movimientos/<int:mov_id>/eliminar", methods=["POST"])
    @login_required
    def eliminar_movimiento(mov_id):
        try:
            api("DELETE", f"/movimientos/{mov_id}")
            flash("Movimiento eliminado.", "info")
        except ErrorAPI as e:
            flash(str(e), "danger")
        return redirect(url_for("movimientos", mes=request.form.get("mes")))

    # ---------- CU-05 Definir presupuesto ----------
    @app.route("/presupuestos", methods=["GET", "POST"])
    @login_required
    def presupuestos():
        mes = request.values.get("mes") or date.today().strftime("%Y-%m")
        if request.method == "POST":
            try:
                limite = Decimal(request.form.get("limite", "")).quantize(Decimal("0.01"))
            except InvalidOperation:
                limite = None
            if limite is None or limite <= 0:
                flash("El límite debe ser un número mayor que cero.", "danger")
            else:
                pres_id = request.form.get("presupuesto_id", type=int)
                try:
                    if pres_id:   # ya existe -> PUT (actualiza)
                        api("PUT", f"/presupuestos/{pres_id}", json={"limite": str(limite)})
                        flash("Presupuesto actualizado.", "success")
                    else:         # no existe -> POST (crea)
                        api("POST", "/presupuestos", json={"categoria_id": request.form.get("categoria_id", type=int),
                                                           "mes": mes, "limite": str(limite)})
                        flash("Presupuesto creado.", "success")
                except ErrorAPI as e:
                    flash(str(e), "danger")
            return redirect(url_for("presupuestos", mes=mes))
        try:
            categorias = api("GET", "/categorias", params={"tipo": "gasto"})
            existentes = {p["categoria_id"]: p for p in api("GET", "/presupuestos", params={"mes": mes})}
        except ErrorAPI as e:
            flash(str(e), "danger")
            categorias, existentes = [], {}
        filas = [{"categoria": c, "presupuesto": existentes.get(c["id"])} for c in categorias]
        return render_template("presupuestos.html", filas=filas, mes=mes)

    # ---------- CU-06 Ver panel financiero ----------
    @app.route("/panel")
    @login_required
    def panel():
        mes = request.args.get("mes") or date.today().strftime("%Y-%m")
        try:
            datos = api("GET", "/resumen", params={"mes": mes})
        except ErrorAPI as e:
            flash(str(e), "danger")
            datos = {"ingresos": 0, "gastos": 0, "balance": 0, "gastos_por_categoria": [], "presupuestos": []}
        return render_template("panel.html", d=datos, mes=mes)

    @app.errorhandler(404)
    def no_encontrado(_):
        return render_template("404.html"), 404

    return app
