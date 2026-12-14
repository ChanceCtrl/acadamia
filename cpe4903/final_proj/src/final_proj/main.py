import os
import subprocess
import zipfile

import cv2
import numpy as np
import pandas as pd
import tensorflow as tf
from tensorflow.keras import layers, models

DATA_DIR = "facial_data"
MODEL_PATH = "facial_landmarks.keras"


IMAGE_SIZE = 96
BATCH_SIZE = 64
EPOCHS = 30

os.makedirs(DATA_DIR, exist_ok=True)

DATA_DIR = "facial_data"
os.makedirs(DATA_DIR, exist_ok=True)

DATA_URL = (
    "https://raw.githubusercontent.com/"
    "ruchawaghulde/Facial-Keypoints-Detection/"
    "master/Data/training.zip"
)


def download_dataset():
    print("Grabbin facial dataset...")

    zip_path = os.path.join(DATA_DIR, "training.zip")
    csv_path = os.path.join(DATA_DIR, "training.csv")

    if os.path.exists(csv_path):
        print("Dataset already exists.")
        return

    subprocess.run(
        ["curl", "-L", "--fail", "--retry", "3", DATA_URL, "-o", zip_path], check=True
    )

    print("Extracting dataset...")

    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(DATA_DIR)

    # Locate training.csv even if nested in a directory
    for root, dirs, files in os.walk(DATA_DIR):
        if "training.csv" in files:
            source = os.path.join(root, "training.csv")

            if source != csv_path:
                os.replace(source, csv_path)

            break

    if not os.path.exists(csv_path):
        raise FileNotFoundError(
            "training.csv was not found in downloaded archive? Go check DATA_URL"
        )

    print("Dataset nabbed")


def load_dataset():
    csv_path = os.path.join(DATA_DIR, "training.csv")

    df = pd.read_csv(csv_path)

    keypoint_columns = [col for col in df.columns if col != "Image"]

    images = []
    landmarks = []

    print("Processing training images...")

    for _, row in df.iterrows():
        if row["Image"] is None:
            continue

        if not isinstance(row["Image"], str):
            continue

        if pd.isna(row[keypoint_columns]).any():
            continue

        image = np.fromstring(row["Image"], sep=" ", dtype=np.float32)

        if len(image) != IMAGE_SIZE * IMAGE_SIZE:
            continue

        image = image.reshape(IMAGE_SIZE, IMAGE_SIZE, 1)

        image /= 255.0

        points = row[keypoint_columns].values.astype(np.float32)

        # Normalize coordinates to 0-1
        points /= IMAGE_SIZE

        images.append(image)
        landmarks.append(points)

    X = np.array(images, dtype=np.float32)
    y = np.array(landmarks, dtype=np.float32)

    print("Training samples:", len(X))
    print("Landmark coordinates:", y.shape[1])

    return X, y


def build_model():

    model = models.Sequential(
        [
            # 96x96 pixel greyscale image
            layers.Input(shape=(96, 96, 1)),
            # Glorifed edge finder
            layers.Conv2D(32, 3, activation="relu"),
            # Downsample
            layers.MaxPooling2D(),
            # Slightly more advanced edge finder
            layers.Conv2D(64, 3, activation="relu"),
            # More downsampling
            layers.MaxPooling2D(),
            # Actually try to identify small things
            layers.Conv2D(128, 3, activation="relu"),
            # Your never gonna belive it
            layers.MaxPooling2D(),
            # Figure out where the small things are relative to the face lines
            layers.Conv2D(256, 3, activation="relu"),
            # Start to get it into readable data
            layers.Flatten(),
            layers.Dense(512, activation="relu"),
            # Reduce overfitting
            layers.Dropout(0.3),
            # Refine output
            layers.Dense(256, activation="relu"),
            # 15 landmarks x 2 coordinates
            layers.Dense(30, activation="sigmoid"),
        ]
    )

    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=0.001),
        loss="mean_squared_error",
        metrics=["mae"],
    )

    return model


def train_model():

    X, y = load_dataset()

    model = build_model()

    model.summary()

    callbacks = [
        tf.keras.callbacks.EarlyStopping(
            monitor="val_loss", patience=5, restore_best_weights=True
        ),
        tf.keras.callbacks.ModelCheckpoint(
            MODEL_PATH, monitor="val_loss", save_best_only=True
        ),
    ]

    print("Starting training...")

    model.fit(
        X,
        y,
        epochs=EPOCHS,
        batch_size=BATCH_SIZE,
        validation_split=0.15,
        callbacks=callbacks,
        shuffle=True,
    )

    model.save(MODEL_PATH)

    print("Model saved: ", MODEL_PATH)

    return model


def track_face(model):

    detector = cv2.FaceDetectorYN.create(
        "models/face_detection_yunet.onnx", "", (640, 480), 0.8, 0.3, 5000
    )

    camera = cv2.VideoCapture(0)

    if not camera.isOpened():
        raise RuntimeError("Cannot open webcam")

    while True:
        ret, frame = camera.read()

        if not ret:
            break

        height, width = frame.shape[:2]

        detector.setInputSize((width, height))

        _, faces = detector.detect(frame)

        if faces is not None:
            for face_data in faces:
                x, y, w, h = face_data[:4].astype(int)

                # Crop detected face
                face = frame[
                    max(0, y) : min(height, y + h), max(0, x) : min(width, x + w)
                ]

                if face.size == 0:
                    continue

                # Prepare input for TensorFlow
                gray = cv2.cvtColor(face, cv2.COLOR_BGR2GRAY)

                resized = cv2.resize(gray, (96, 96))

                normalized = resized.astype(np.float32) / 255.0

                normalized = normalized.reshape(1, 96, 96, 1)

                # Predict landmarks
                predictions = model.predict(normalized, verbose=0)[0]

                # Draw face rectangle
                cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 0), 2)

                # Draw landmarks
                points = predictions.reshape(-1, 2)

                for px, py in points:
                    px = int(x + px * w)
                    py = int(y + py * h)

                    cv2.circle(frame, (px, py), 3, (0, 0, 255), -1)

                # Face center
                center_x = x + w // 2
                center_y = y + h // 2

                cv2.circle(frame, (center_x, center_y), 5, (255, 0, 0), -1)

                cv2.putText(
                    frame,
                    f"Position: {center_x}, {center_y}",
                    (x, max(20, y - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (0, 255, 0),
                    2,
                )

        cv2.imshow("Facial Tracking with landmark tracking", frame)

        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

    camera.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    download_dataset()

    if os.path.exists(MODEL_PATH):
        print("Loading existing model...")

        model = tf.keras.models.load_model(MODEL_PATH)

    else:
        model = train_model()

    track_face(model)
