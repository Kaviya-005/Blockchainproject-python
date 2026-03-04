from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

class Evidence(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(150), nullable=False)
    file_hash = db.Column(db.String(64), nullable=False)

    def __repr__(self):
        return f'<Evidence {self.filename}>'
