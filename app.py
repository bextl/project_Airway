import os
import base64
from io import BytesIO

from flask import Flask, request, jsonify, send_from_directory, send_file, Response
from src.back_krisha import *
from src.plotter import *
from flask_cors import CORS
from concurrent.futures import ThreadPoolExecutor
from src.osm import count_objects, start_almaty_preload, almaty_status, in_coverage, resolve_category

app = Flask(__name__)
CORS(app)  # Enable CORS for all routes


# Download OSM objects for Almaty once in the background and count them locally:
# public Overpass servers are often overloaded.
start_almaty_preload()


@app.route("/docs")
def docs():
    return send_from_directory("static", "docs.html")


@app.route("/openapi.yaml")
def openapi_spec():
    return send_from_directory("static", "openapi.yaml", mimetype="application/yaml")


@app.route("/")
def index():
    return send_from_directory("static", "docs.html")


@app.route("/privacy")
def privacy():
    return send_from_directory("static", "privacy.html")


@app.route("/health")
def health():
    return jsonify(status="ok", osm_almaty=almaty_status())

@app.route("/analyze/kolesa", methods=["POST"])
def analyze_kolesa():
    if not os.getenv('OPENAI_API_KEY'):
        return jsonify({"error": "LLM unavailable: OPENAI_API_KEY is not set on this server"}), 503
    try:

        data = request.json

        html_data = data.get('html')
        car_data = read_remote_kolesa_page(html_data)
        car_emission_and_recs_tuple = request_metrics_and_recommendations(car_data)
        car_emission_data = car_emission_and_recs_tuple[0]

        gas_mileage = car_emission_data["Gas expenditure"]
        co2_val = car_emission_data["CO2"]
        car_recommendations_ev_nonev, nonev_recs, ev_recs = get_car_recommendations(car_data['price'])

        gas_mileage_number = extract_gas_mileage(gas_mileage)
        co2_val_number = extract_co2_emissions(co2_val)

        ecofriendly_index_car = ((gas_mileage_number * 10) + co2_val_number) / 1000
        effect_index_numeric = ecofriendly_index_car

        if ecofriendly_index_car >= 0.5:
            rgbColor = [131, 0, 0]
            effect_index = "Опасное"
        if ecofriendly_index_car >= 0.3 and ecofriendly_index_car < 0.5:
            rgbColor = [255, 225, 20]
            effect_index = "Высокое"
        if ecofriendly_index_car >= 0.2 and ecofriendly_index_car < 0.3:
            rgbColor = [198, 239, 86]
            effect_index = "Среднее"
        if ecofriendly_index_car >= 0 and ecofriendly_index_car < 0.2:
            rgbColor = [27, 152, 3]
            effect_index = "Низкое"

        emission_data = {'gas_mileage': gas_mileage_number,
                         'effect_index': effect_index,
                         "effect_index_numeric": effect_index_numeric,
                         'rgbColor': rgbColor,
                         'ev_car_recs': ev_recs,
                         'nonev_car_recs': nonev_recs,
                         }
        emission_data.update(car_data)
        return jsonify(emission_data)
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route("/analyze/krisha", methods=["POST"])
def analyze_krisha():
    try:  # error is here in the try block

        data = request.json

        coordinates = data.get('coords')

        if not coordinates:
            return jsonify({"error": "Coordinates missing"}), 400

        try:
            lat, lon = float(coordinates['lat']), float(coordinates['lon'])
        except (KeyError, TypeError, ValueError):
            return jsonify({"error": "coords must contain numeric lat and lon"}), 400
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return jsonify({"error": "coords out of range"}), 400
        new_coords = {'Latitude': lat, 'Longitude': lon}

        result = access_metrics(new_coords)

        result['latitude'] = new_coords['Latitude']
        result['longitude'] = new_coords['Longitude']
        # Sensor data exists only for Almaty; elsewhere the nearest sensor is far away
        result['air_available'] = bool(43.0 < lat < 43.45 and 76.6 < lon < 77.2)
        result['air_data_source'] = "Sergek sensors snapshot, 2024"

        aq_index_numeric_saved = result['aq_index_numeric']

        if aq_index_numeric_saved <= 40:
            result['aq_index_numeric'] = "Чистый воздух"
        if 50 >= aq_index_numeric_saved > 40:
            result['aq_index_numeric'] = "Минимальная"
        if 70 >= aq_index_numeric_saved > 50:
            result['aq_index_numeric'] = "Средняя"
        if 80 >= aq_index_numeric_saved > 70:
            result['aq_index_numeric'] = "Повышенная"
        if 90 > aq_index_numeric_saved > 80:
            result['aq_index_numeric'] = "Высокая"
        if aq_index_numeric_saved >= 90:
            result['aq_index_numeric'] = "Опасная"

        # parks and EV chargers are fetched in parallel from OpenStreetMap
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_parks = pool.submit(count_objects, new_coords['Latitude'], new_coords['Longitude'], 800, "парк")
            f_ev = pool.submit(count_objects, new_coords['Latitude'], new_coords['Longitude'], 500, "зарядка")
            parks, ev_chargers = f_parks.result(), f_ev.result()

        ## missing the numeric number of aq
        result.update({"aq_index_numeric_int": aq_index_numeric_saved,
            "num_of_parks": parks,
                       "num_of_ev_chargers": ev_chargers})

        return jsonify(result)

    except Exception as e:
        print(f"Error: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route("/get_krisha_report", methods=["POST"])
def get_krisha_report():
    try:

        data = (request.json or {}).get('data', {})
        required = ['latitude', 'longitude', 'aq_index_numeric_int', 'aq_index_color', 'color_pm25',
                    'color_pm10', 'color_co', 'pm25', 'pm10', 'co']
        missing = [k for k in required if k not in data]
        if missing:
            return jsonify({"error": "missing fields in data", "fields": missing}), 400

       # text_for_report = generate_gpt_apartment_report(data)
        image_base64 = test_generate_report_for_an_apartment(
            data['latitude'],
            data['longitude'],
            data['aq_index_numeric_int'],
            data['aq_index_color'],
            data['color_pm25'],
            data['color_pm10'],
            data['color_co'],
            data['pm25'],
            data['pm10'],
            data['co'],
            ""
        )

        new_dict = {'report_image': image_base64}
        return jsonify(new_dict)

    except Exception as e:
        print(f"Ayyy: {e}")
        return jsonify({"error": "Internal server error"}), 500


@app.route("/get_kolesa_report", methods=["POST"])
def get_kolesa_report():
    try:

        data = request.json.get('data', {})

        image_base64 = generate_report_for_a_car(
            data['car_title'],
            data['generation'],
            data['engine_displacement'],
            data['distance run (km)'],
            data['N-wheel drive'],
            data['price'],
            data['gas_mileage'],
            data['effect_index_numeric'],
        )

        new_dict = {'report_image': image_base64}
        return jsonify(new_dict)

    except Exception as e:
        print(f"Ayyy: {e}")
        return jsonify({"error": "Internal server error"}), 500


@app.route("/find_objects", methods=["POST"])
def find_objects():


    data = request.json or {}
    coords = data.get('coords')
    if not coords:
        return jsonify({"error": "Coordinates missing"}), 400
    object_to_search = data.get('objectType')
    if not resolve_category(object_to_search):
        return jsonify({"error": "unknown objectType"}), 400
    distance = data.get('distance')
    try:
        distance = int(distance)
    except (TypeError, ValueError):
        return jsonify({"error": "distance must be an integer (meters)"}), 400
    if not 50 <= distance <= 3000:
        return jsonify({"error": "distance must be between 50 and 3000 meters"}), 400
    try:
        coords = {'lat': float(coords['lat']), 'lon': float(coords['lon'])}
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "coords must contain numeric lat and lon"}), 400


    two_gis_key = None

    number_of_objects = make_2gis_request_and_return_object_count(
    two_gis_key,
    coords['lat'],
    coords['lon'],
    "",
    distance,
    object_to_search
    )

    if not in_coverage(coords['lat'], coords['lon']):
        return jsonify({"error": "Infrastructure search is available only for Almaty"}), 422
    if number_of_objects is None:
        return jsonify({"error": "Map data unavailable"}), 503
    return jsonify(count=number_of_objects)


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.getenv('PORT', 5000)))
