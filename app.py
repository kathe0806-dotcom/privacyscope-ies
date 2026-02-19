import streamlit as st
import pandas as pd
import numpy as np
from io import BytesIO
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

st.set_page_config(page_title="PrivacyScope IES", layout="wide")

st.title("PrivacyScope IES — Análisis de Riesgo de Reidentificación")
st.caption("Sube un CSV o Excel y obtén métricas de k-anonimidad y recomendaciones (Open Data vs Uso interno).")

# ---------- Helpers ----------
def load_file(uploaded_file):
    name = uploaded_file.name.lower()
    if name.endswith(".csv"):
        return pd.read_csv(uploaded_file)
    elif name.endswith(".xlsx") or name.endswith(".xls"):
        xls = pd.ExcelFile(uploaded_file)
        sheet = st.selectbox("Selecciona la hoja", xls.sheet_names, index=0)
        return pd.read_excel(uploaded_file, sheet_name=sheet)
    else:
        st.error("Formato no soportado. Sube CSV o Excel.")
        return None

def calc_k_metrics(df, qids):
    if not qids:
        return None

    grp = df.groupby(qids, dropna=False).size().rename("k")
    merged = df.merge(grp.reset_index(), on=qids, how="left")
    k = merged["k"]

    return {
        "k_min": int(k.min()),
        "p_k1": float((k == 1).mean()),
        "p_klt5": float((k < 5).mean()),
        "p_klt10": float((k < 10).mean())
    }

def make_pdf_report(summary_text, table_df):
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter

    y = height - 50
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, y, "PrivacyScope IES — Reporte de Riesgo de Reidentificación")
    y -= 30

    c.setFont("Helvetica", 10)
    for line in summary_text.split("\n"):
        c.drawString(50, y, line[:110])
        y -= 14
        if y < 80:
            c.showPage()
            y = height - 50

    c.showPage()
    c.setFont("Helvetica-Bold", 12)
    c.drawString(50, height - 50, "Tabla de variables (perfilado básico)")
    y = height - 80

    c.setFont("Helvetica", 9)
    cols = list(table_df.columns)
    c.drawString(50, y, " | ".join(cols)[:110])
    y -= 14

    for _, row in table_df.iterrows():
        line = " | ".join([str(row[col]) for col in cols])
        c.drawString(50, y, line[:110])
        y -= 12
        if y < 80:
            c.showPage()
            y = height - 50

    c.save()
    buffer.seek(0)
    return buffer

# ---------- UI ----------
uploaded = st.file_uploader("Sube tu archivo (CSV o Excel)", type=["csv", "xlsx", "xls"])

if uploaded:
    df = load_file(uploaded)

    if df is not None:
        df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]

        st.subheader("Vista previa")
        st.dataframe(df.head(20), use_container_width=True)

        st.subheader("Selección de Cuasi-identificadores (QIDs)")
        st.caption("Elige las columnas que podrían reidentificar a una persona al combinarse.")
        qids = st.multiselect("Selecciona QIDs", options=list(df.columns))

        col1, col2 = st.columns(2)
        with col1:
            objetivo = st.radio("Objetivo", ["Uso interno (k≥5)", "Datos abiertos (k≥10)"], index=0)
        with col2:
            k_target = 5 if "interno" in objetivo.lower() else 10
            k_target = st.number_input("Umbral k (editable)", min_value=2, max_value=30, value=int(k_target))

        metrics = calc_k_metrics(df, qids)

        st.subheader("Resultados")
        if metrics is None:
            st.warning("Selecciona al menos un QID para calcular k-anonimidad.")
        else:
            st.metric("k mínimo (k_min)", metrics["k_min"])
            st.write(f"- % registros con k=1: **{metrics['p_k1']*100:.1f}%**")
            st.write(f"- % registros con k<5: **{metrics['p_klt5']*100:.1f}%**")
            st.write(f"- % registros con k<10: **{metrics['p_klt10']*100:.1f}%**")

            if metrics["k_min"] >= k_target and metrics["p_k1"] == 0:
                st.success("✅ Cumple el umbral seleccionado para el objetivo.")
                riesgo = "Bajo"
            elif metrics["k_min"] == 1 or metrics["p_k1"] >= 0.05:
                st.error("❌ Riesgo ALTO: hay registros únicos (k=1) o k_min muy bajo.")
                riesgo = "Alto"
            else:
                st.warning("⚠️ Riesgo MEDIO: se recomienda generalización o reducir granularidad.")
                riesgo = "Medio"

            st.subheader("Recomendaciones")
            if "Datos abiertos" in objetivo:
                st.write("**Para datos abiertos:**")
                if riesgo == "Alto":
                    st.write("- Publicar **solo datos agregados** (tablas).")
                    st.write("- Generalizar QIDs (ej: región en vez de municipio, rangos de edad).")
                elif riesgo == "Medio":
                    st.write("- Generalizar al menos 1–2 QIDs y recalcular hasta k≥10.")
                    st.write("- Evitar categorías raras (agrupar en OTROS).")
                else:
                    st.write("- Publicable como microdatos generalizados si no hay identificadores directos.")
            else:
                st.write("**Para uso interno:**")
                if riesgo == "Alto":
                    st.write("- Se recomienda **seudonimización** o tokenización para IDs y control de acceso.")
                    st.write("- Generalizar QIDs si el uso no requiere granularidad.")
                elif riesgo == "Medio":
                    st.write("- Ajustar granularidad de QIDs para lograr k≥5.")
                else:
                    st.write("- Apto para uso interno con controles estándar.")

            # Perfilado básico para el PDF
            prof = pd.DataFrame({
                "columna": df.columns,
                "tipo": [str(df[c].dtype) for c in df.columns],
                "%_nulos": [round(df[c].isna().mean()*100, 1) for c in df.columns],
                "%_unicos": [round(df[c].nunique(dropna=False)/len(df)*100, 1) for c in df.columns]
            }).sort_values("%_unicos", ascending=False)

            summary = (
                f"Objetivo: {objetivo}\n"
                f"Umbral k: {k_target}\n"
                f"Riesgo global: {riesgo}\n"
                f"k_min: {metrics['k_min']}\n"
                f"%k=1: {metrics['p_k1']*100:.1f}%\n"
                f"%k<5: {metrics['p_klt5']*100:.1f}%\n"
                f"%k<10: {metrics['p_klt10']*100:.1f}%\n"
                f"QIDs usados: {', '.join(qids)}\n"
            )

            pdf = make_pdf_report(summary, prof.head(25))
            st.download_button(
                "📄 Descargar Reporte PDF",
                data=pdf,
                file_name="reporte_privacyscope_ies.pdf",
                mime="application/pdf"
            )