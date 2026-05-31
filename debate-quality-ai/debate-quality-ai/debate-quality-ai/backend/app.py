from flask import Flask, render_template, request, session, redirect, url_for, jsonify
from flask_sqlalchemy import SQLAlchemy
from analyzer import analyze_text, generate_analysis_text, get_recommendation
from fetch_data import fetch_debate_data
import plotly.express as px
import pandas as pd
from datetime import date
import os
import json
from openai import OpenAI
from dotenv import load_dotenv

# Load .env before anything else
load_dotenv()

app = Flask(__name__, 
            template_folder="../frontend/templates", 
            static_folder="../frontend/static")
app.secret_key = "debate-quality-secret-key"

from database import db, DebateRecord, init_db

# Initialize database with the app
init_db(app)

# No longer needed here, moved to database.py

_api_key = os.getenv("OPENAI_API_KEY", "")
client   = OpenAI(api_key=_api_key) if _api_key else None


def build_charts(metrics):
    df = pd.DataFrame({
        "Metric": ["Argument Clarity", "Evidence Usage", "Logical Consistency", "Civility", "Topic Relevance"],
        "Score":  [metrics["argument_clarity"], metrics["evidence_usage"],
                   metrics["logical_consistency"], metrics["civility"], metrics["topic_relevance"]]
    })

    fig_radar = px.line_polar(df, r='Score', theta='Metric', line_close=True)
    fig_radar.update_traces(fill='toself', fillcolor='rgba(30,64,175,0.2)', line_color='#1e40af')
    fig_radar.update_layout(
        polar=dict(radialaxis=dict(visible=True, range=[0, 100])),
        showlegend=False, margin=dict(l=40, r=40, t=20, b=20),
        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
        height=260
    )

    fig_bar = px.bar(df, x="Metric", y="Score", color="Metric",
                     color_discrete_sequence=['#facc15','#facc15','#1e40af','#1e40af','#16a34a'])
    fig_bar.update_layout(
        showlegend=False, margin=dict(l=20, r=20, t=20, b=80),
        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
        yaxis=dict(range=[0, 100]),
        height=260
    )

    return (
        fig_radar.to_html(full_html=False, config={'displayModeBar': False}),
        fig_bar.to_html(full_html=False, config={'displayModeBar': False}),
    )


@app.route("/", methods=["GET", "POST"])
def home():
    if request.method == "POST":
        speech        = request.form.get("speech", "").strip()
        topic         = request.form.get("topic", "").strip()
        speakers      = int(request.form.get("speakers", 1))
        interruptions = int(request.form.get("interruptions", 0))
        fallacies     = int(request.form.get("fallacies", 0))
        citations     = int(request.form.get("citations", 0))

        if speech:
            metrics        = analyze_text(speech, topic, interruptions, fallacies,
                                          citations, speakers, openai_client=client)
            analysis_text  = generate_analysis_text(metrics, speakers)
            recommendation = get_recommendation(metrics)
            radar_html, bar_html = build_charts(metrics)

            # Save to Database
            new_record = DebateRecord(
                topic=topic if topic else speech[:50].strip().replace("\n", " ") + ("..." if len(speech) > 50 else ""),
                date=f"{date.today().month}/{date.today().day}/{date.today().year}",
                score=metrics["quality"],
                analysis_text=analysis_text,
                recommendation=recommendation,
                quality=metrics["quality"],
                argument_clarity=metrics["argument_clarity"],
                evidence_usage=metrics["evidence_usage"],
                logical_consistency=metrics["logical_consistency"],
                civility=metrics["civility"],
                topic_relevance=metrics["topic_relevance"],
                speakers_detected=metrics.get("speakers_detected", speakers),
                interruptions_detected=metrics.get("interruptions_detected", interruptions),
                fallacies_detected=metrics.get("fallacies_detected", fallacies),
                citations_detected=metrics.get("citations_detected", citations),
                flags_json=json.dumps(metrics.get("flags", []))
            )
            db.session.add(new_record)
            db.session.commit()

            history = DebateRecord.query.order_by(DebateRecord.id.desc()).limit(3).all()
            return render_template("index.html",
                                   metrics=metrics,
                                   analysis_text=analysis_text,
                                   recommendation=recommendation,
                                   radar_html=radar_html,
                                   bar_html=bar_html,
                                   show_results=True,
                                   history=history,
                                   topic=topic,
                                   speakers=speakers,
                                   score_reasoning=metrics.get("score_reasoning", {}),
                                   ai_powered=client is not None)

    history = DebateRecord.query.order_by(DebateRecord.id.desc()).limit(3).all()
    return render_template("index.html", show_results=False,
                           history=history,
                           ai_powered=client is not None)

@app.route("/view/<int:debate_id>")
def view_debate(debate_id):
    record = DebateRecord.query.get_or_404(debate_id)
    
    # Reconstruct metrics dict for the template
    metrics = {
        "quality": record.quality,
        "argument_clarity": record.argument_clarity,
        "evidence_usage": record.evidence_usage,
        "logical_consistency": record.logical_consistency,
        "civility": record.civility,
        "topic_relevance": record.topic_relevance,
        "speakers_detected": record.speakers_detected,
        "interruptions_detected": record.interruptions_detected,
        "fallacies_detected": record.fallacies_detected,
        "citations_detected": record.citations_detected,
        "flags": json.loads(record.flags_json)
    }
    
    radar_html, bar_html = build_charts(metrics)
    history = DebateRecord.query.order_by(DebateRecord.id.desc()).all()
    
    return render_template("index.html",
                           metrics=metrics,
                           analysis_text=record.analysis_text,
                           recommendation=record.recommendation,
                           radar_html=radar_html,
                           bar_html=bar_html,
                           show_results=True,
                           history=history,
                           topic=record.topic,
                           speakers=record.speakers_detected,
                           score_reasoning={}, # Reasoning is not stored, but could be
                           ai_powered=client is not None)


@app.route("/delete/<int:item_id>", methods=["POST"])
def delete_history(item_id):
    record = DebateRecord.query.get_or_404(item_id)
    db.session.delete(record)
    db.session.commit()
    return redirect(url_for("home"))


@app.route("/live")
def live():
    speeches = fetch_debate_data()
    history = DebateRecord.query.order_by(DebateRecord.id.desc()).all()
    return render_template("live.html", speeches=speeches, history=history)


@app.route("/transcribe", methods=["POST"])
def transcribe():
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400

    if not client:
        return jsonify({"error": "OpenAI API key not configured"}), 500

    file = request.files["file"]
    os.makedirs("uploads", exist_ok=True)
    temp_path = os.path.join("uploads", file.filename)
    file.save(temp_path)

    try:
        with open(temp_path, "rb") as f:
            result = client.audio.transcriptions.create(
                model="whisper-1",
                file=f
            )
        os.remove(temp_path)
        return jsonify({"transcript": result.text})
    except Exception as e:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        return jsonify({"error": str(e)}), 500


@app.route("/api/analyze", methods=["POST"])
def api_analyze():
    body = request.get_json(force=True)

    speech        = body.get("speech", "")
    topic         = body.get("topic", "")
    speakers      = body.get("speakers", 1)
    interruptions = body.get("interruptions", 0)
    fallacies     = body.get("logical_fallacies", 0)
    citations     = body.get("evidence_citations", 0)
    debate_id     = body.get("debate_id", "N/A")

    if not speech:
        return jsonify({"error": "speech field is required"}), 400

    metrics        = analyze_text(speech, topic, interruptions, fallacies,
                                  citations, speakers, openai_client=client)
    recommendation = get_recommendation(metrics)

    return jsonify({
        "debate_id": debate_id,
        "topic": topic,
        "ai_powered": client is not None,
        "debate_quality_report": {
            "argument_clarity":       metrics["argument_clarity"],
            "evidence_usage":         metrics["evidence_usage"],
            "logical_consistency":    metrics["logical_consistency"],
            "civility_score":         metrics["civility"],
            "topic_relevance":        metrics["topic_relevance"],
            "debate_quality_score":   metrics["quality"],
            "issue_flags":            metrics.get("flags", []),
            "interruptions_detected": metrics.get("interruptions_detected", interruptions),
            "fallacies_detected":     metrics.get("fallacies_detected", fallacies),
            "citations_detected":     metrics.get("citations_detected", citations),
            "speakers_detected":      metrics.get("speakers_detected", speakers),
        },
        "detailed_analysis": metrics.get("ai_analysis", ""),
        "recommendation":    recommendation,
    })


if __name__ == "__main__":
    # In Docker, we MUST listen on 0.0.0.0 to be accessible from the host
    app.run(host='0.0.0.0', port=5000, debug=True)