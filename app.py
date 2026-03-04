import os
import json
import hashlib
import time
from datetime import datetime
from flask import Flask, request, redirect, url_for, render_template, session, abort, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from werkzeug.utils import secure_filename

# ------------------ Setup ------------------

os.makedirs('instance', exist_ok=True)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "super-secret-key-please-change")

basedir = os.path.abspath(os.path.dirname(__file__))
db_path = os.path.join(basedir, 'instance', 'evidence.db')
blockchain_path = os.path.join(basedir, 'instance', 'blockchain.json')

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + db_path
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# Make time available in all templates
@app.context_processor
def inject_time():
    import time
    return dict(time=time)

# ------------------ Database Model ------------------

class Evidence(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(150))
    file_type = db.Column(db.String(50))
    file_link = db.Column(db.String(250), nullable=True)
    hash_value = db.Column(db.String(64))
    description = db.Column(db.String(250))
    verified = db.Column(db.Boolean, default=False)
    uploaded_by = db.Column(db.String(100))
    upload_time = db.Column(db.String(50))
    chain_of_custody = db.Column(db.String(250), default="Uploaded")

# ------------------ Blockchain Classes ------------------

class Block:
    def __init__(self, index, evidence_filename, evidence_hash, timestamp, previous_hash, nonce=0, hash_value=None):
        self.index = index
        self.evidence_filename = evidence_filename
        self.evidence_hash = evidence_hash
        self.timestamp = timestamp
        self.previous_hash = previous_hash
        self.nonce = nonce
        self.hash = hash_value or self.compute_hash()

    def compute_hash(self):
        block_string = f"{self.index}{self.evidence_filename}{self.evidence_hash}{self.timestamp}{self.previous_hash}{self.nonce}"
        return hashlib.sha256(block_string.encode()).hexdigest()

    def mine_block(self, difficulty):
        while not self.hash.startswith("0" * difficulty):
            self.nonce += 1
            self.hash = self.compute_hash()

    def to_dict(self):
        return {
            "index": self.index,
            "evidence_filename": self.evidence_filename,
            "evidence_hash": self.evidence_hash,
            "timestamp": self.timestamp,
            "previous_hash": self.previous_hash,
            "nonce": self.nonce,
            "hash": self.hash
        }

    @staticmethod
    def from_dict(d):
        return Block(
            d["index"],
            d["evidence_filename"],
            d["evidence_hash"],
            d["timestamp"],
            d["previous_hash"],
            nonce=d.get("nonce", 0),
            hash_value=d.get("hash")
        )

class Blockchain:
    def __init__(self, persist_path=None, difficulty=3):
        self.chain = []
        self.persist_path = persist_path
        self.difficulty = difficulty

        if persist_path and os.path.exists(persist_path):
            try:
                self.load_from_file()
            except:
                self.create_genesis_block()
                self.save_to_file()
        else:
            self.create_genesis_block()
            self.save_to_file()

    def create_genesis_block(self):
        genesis = Block(0, "Genesis", "0", time.time(), "0")
        genesis.mine_block(self.difficulty)
        self.chain = [genesis]

    def add_block(self, filename, evidence_hash):
        index = len(self.chain)
        previous_hash = self.chain[-1].hash
        block = Block(index, filename, evidence_hash, time.time(), previous_hash)
        block.mine_block(self.difficulty)
        self.chain.append(block)
        self.save_to_file()
        return block

    def is_chain_valid(self):
        for i in range(1, len(self.chain)):
            current = self.chain[i]
            previous = self.chain[i - 1]

            if current.hash != current.compute_hash():
                return False
            if current.previous_hash != previous.hash:
                return False
            if not current.hash.startswith("0" * self.difficulty):
                return False

        return True

    def save_to_file(self):
        if not self.persist_path:
            return
        with open(self.persist_path, "w") as f:
            json.dump([b.to_dict() for b in self.chain], f, indent=2)

    def load_from_file(self):
        with open(self.persist_path, "r") as f:
            data = json.load(f)
        self.chain = [Block.from_dict(d) for d in data]

# Initialize blockchain
blockchain = Blockchain(persist_path=blockchain_path, difficulty=3)

with app.app_context():
    db.create_all()

def current_time_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

# ------------------ Routes ------------------

@app.route('/')
def index():
    return redirect(url_for('role_select'))

@app.route('/home')
def home():
    if 'role' not in session:
        return redirect(url_for('role_select'))

    evidences = Evidence.query.all()

    return render_template(
        'dashboard.html',
        evidences=evidences,
        total_evidence=len(evidences),
        verified_count=len([e for e in evidences if e.verified]),
        pending_count=len([e for e in evidences if not e.verified]),
        blockchain=blockchain.chain,
        blockchain_valid=blockchain.is_chain_valid()
    )

@app.route('/role', methods=['GET', 'POST'])
def role_select():
    if request.method == 'POST':
        role = request.form.get('role')
        if role not in ('uploader', 'admin', 'ceo'):
            flash("Invalid role selected")
            return redirect(url_for('role_select'))
        session['role'] = role
        return redirect(url_for('home'))
    return render_template('role_select.html')

@app.route('/logout')
def logout():
    session.pop('role', None)
    return redirect(url_for('role_select'))

# ------------------ UPDATED UPLOAD ROUTE ------------------

@app.route('/upload', methods=['GET', 'POST'])
def upload():
    if 'role' not in session:
        return redirect(url_for('role_select'))

    if request.method == 'POST':
        try:
            uploaded_by = request.form.get('uploaded_by', 'Unknown')
            description = request.form.get('description', '')
            file = request.files.get('file')

            if not file or file.filename == '':
                return jsonify({"success": False, "message": "No file selected"}), 400

            secure_name = secure_filename(file.filename)
            filename = f"{int(time.time())}_{secure_name}"
            save_path = os.path.join('instance', filename)
            file.save(save_path)

            with open(save_path, "rb") as f:
                file_hash = hashlib.sha256(f.read()).hexdigest()

            file_type = file.content_type
            blockchain.add_block(filename, file_hash)

            new_evidence = Evidence(
                filename=filename,
                file_type=file_type,
                file_link=None,
                hash_value=file_hash,
                description=description,
                uploaded_by=uploaded_by,
                upload_time=current_time_str(),
                chain_of_custody=f"Uploaded by {uploaded_by}"
            )

            db.session.add(new_evidence)
            db.session.commit()

            return jsonify({"success": True})

        except Exception as e:
            print("UPLOAD ERROR:", e)
            return jsonify({"success": False, "message": str(e)}), 500

    return render_template('upload.html')

# ----------------------------------------------------------

from flask import send_from_directory

@app.route('/evidence/<filename>')
def evidence_file(filename):
    if 'role' not in session:
        return redirect(url_for('role_select'))

    return send_from_directory('instance', filename)

@app.route('/verify/<int:evidence_id>', methods=['POST'])
def verify_evidence(evidence_id):
    if 'role' not in session:
        return redirect(url_for('role_select'))

    e = Evidence.query.get(evidence_id)
    if not e:
        return "Evidence not found", 404

    if e.file_type != "link":
        file_path = os.path.join('instance', e.filename)
        if not os.path.exists(file_path):
            flash("File missing.")
            return redirect(url_for('home'))

        with open(file_path, "rb") as f:
            current_hash = hashlib.sha256(f.read()).hexdigest()
    else:
        current_hash = hashlib.sha256(e.filename.encode()).hexdigest()

    block = next((b for b in blockchain.chain if b.evidence_filename == e.filename), None)

    if block and block.evidence_hash == current_hash:
        e.verified = True
        e.chain_of_custody += " → Verified"
    else:
        e.verified = False
        e.chain_of_custody += " → Tampered"

    db.session.commit()
    return redirect(url_for('home'))

@app.route('/delete/<int:evidence_id>', methods=['POST'])
def delete_evidence(evidence_id):
    if 'role' not in session:
        return redirect(url_for('role_select'))

    # Optional: Only admin & ceo can delete
    if session.get('role') not in ('admin', 'ceo'):
        return abort(403)

    evidence = Evidence.query.get(evidence_id)

    if not evidence:
        return "Evidence not found", 404

    # Delete file from folder if it's not a link
    if evidence.file_type != "link":
        file_path = os.path.join('instance', evidence.filename)
        if os.path.exists(file_path):
            os.remove(file_path)

    db.session.delete(evidence)
    db.session.commit()

    return redirect(url_for('home'))

@app.route('/blockchain')
def blockchain_page():
    if 'role' not in session:
        return redirect(url_for('role_select'))

    if session.get('role') not in ('admin', 'ceo'):
        return abort(403)

    return render_template(
        'blockchain.html',
        blockchain=blockchain.chain,
        blockchain_valid=blockchain.is_chain_valid()
    )

@app.route('/chain')
def chain_of_custody():
    if 'role' not in session:
        return redirect(url_for('role_select'))

    evidences = Evidence.query.all()
    return render_template('chain_of_custody.html', evidences=evidences)

if __name__ == '__main__':
    app.run(debug=True)