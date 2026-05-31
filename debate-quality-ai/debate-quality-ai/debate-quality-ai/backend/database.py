import os
import time
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.exc import OperationalError

db = SQLAlchemy()

class DebateRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    topic = db.Column(db.String(255), nullable=False)
    date = db.Column(db.String(50), nullable=False)
    score = db.Column(db.Integer, nullable=False)
    
    # Full analysis results
    analysis_text = db.Column(db.Text, nullable=False)
    recommendation = db.Column(db.Text, nullable=False)
    
    # Detailed metrics
    quality = db.Column(db.Integer, nullable=False)
    argument_clarity = db.Column(db.Integer, nullable=False)
    evidence_usage = db.Column(db.Integer, nullable=False)
    logical_consistency = db.Column(db.Integer, nullable=False)
    civility = db.Column(db.Integer, nullable=False)
    topic_relevance = db.Column(db.Integer, nullable=False)
    
    # AI Detected Counts
    speakers_detected = db.Column(db.Integer, default=1)
    interruptions_detected = db.Column(db.Integer, default=0)
    fallacies_detected = db.Column(db.Integer, default=0)
    citations_detected = db.Column(db.Integer, default=0)
    
    # Flags (stored as JSON)
    flags_json = db.Column(db.Text, default="[]")

def init_db(app):
    """Initialize the database with fallback logic."""
    # Database Configuration
    _db_url = os.getenv("DATABASE_URL", "sqlite:///debate_records.db")
    if _db_url.startswith("postgres://"): # Handle old Heroku style URLs
        _db_url = _db_url.replace("postgres://", "postgresql://", 1)

    app.config['SQLALCHEMY_DATABASE_URI'] = _db_url
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    
    db.init_app(app)
    
    retries = 3
    primary_url = app.config['SQLALCHEMY_DATABASE_URI']
    
    # If we are already using sqlite, no need for complex fallback
    if primary_url.startswith("sqlite"):
        try:
            with app.app_context():
                db.create_all()
            print("SQLite database initialized.")
            return
        except Exception as e:
            print(f"Error initializing SQLite: {e}")
            return

    while retries > 0:
        try:
            with app.app_context():
                # Attempt to connect and create tables
                db.create_all()
            print("Successfully connected to primary database!")
            break
        except OperationalError:
            retries -= 1
            if retries > 0:
                print(f"Primary database not ready. Retrying in 2 seconds... ({retries} retries left)")
                time.sleep(2)
            else:
                print("WARNING: Primary database connection failed. Falling back to local SQLite.")
                # Update config to use local SQLite
                app.config['SQLALCHEMY_DATABASE_URI'] = "sqlite:///debate_records.db"
                
                # Re-initialize the database connection for the fallback
                with app.app_context():
                    # Force engine re-creation by clearing any internal caches
                    if hasattr(db, '_engines'):
                        db._engines.clear()
                    elif hasattr(db, 'engines'):
                        try:
                            db.engines.clear()
                        except:
                            pass
                    
                    # Also try to clear the app-specific cache
                    if 'sqlalchemy' in app.extensions:
                        # For some versions, we might need to remove it from extensions
                        # but that's risky. Let's just create the tables manually if needed.
                        pass

                    try:
                        db.create_all()
                    except Exception as e:
                        print(f"Sub-error during fallback create_all: {e}")
                        # Final resort: use the metadata directly with a fresh engine
                        from sqlalchemy import create_engine
                        engine = create_engine(app.config['SQLALCHEMY_DATABASE_URI'])
                        db.metadata.create_all(bind=engine)
                print("Fallback SQLite database active (debate_records.db)")
