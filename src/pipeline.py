# Pipiline to download every biosolids land-application record published by Ohio EPA, verify the download is complete, 
# and store it as a dated file so that each run adds to a history rather than replacing it.


#Import the packages
import requests
import json
from datetime import date


URL = "https://geo.epa.ohio.gov/arcgis/rest/services/SurfaceWater/Biosolids/MapServer/0/query"


# ******************************PSEUDOCODE******************************************
#Ask the Ohio EPA service how many records it holds,
  #matching every record, requesting a count only — not the records themselves.
#Return that number.

#____________________CODE____________________________________________________
def get_total_count():
    params = {
        "where": "1=1",
        "returnCountOnly": "true",
        "f": "json",
    }
    response = requests.get(URL, params=params)
    data = response.json()
    return data["count"]

#********************************PSEUDOCODE******************************************
# Start with an empty collection and a position marker set to zero.

# Repeat:
#     Ask the service for one page of records, starting at the current position,
#       including each record's location and all its attributes.
#     Add the returned records to the collection.
#     Advance the position marker by how many records actually arrived.
#     Report progress.

#     If the service indicates it has sent everything it has,
#         stop repeating.
# Return the collection.

#____________________CODE______________________________________
def fetch_all_features(page_size=1000):
    params={'where':'1=1',
             'outFields':	'*',
             'f':	'geojson',
             'resultRecordCount': page_size} 
    all_features=[]
    offset=0
    while True:
        params['resultOffset']=offset
        data=requests.get(URL, params=params).json()
        all_features.extend(data['features'])
        offset+=len(data['features'])
        print(offset)
        if not data.get('exceededTransferLimit'):
            print('The download was successful')
            break
    return all_features


#********************************PSEUDOCODE******************************************
# Wrap the collection of records in the standard container
#   that geographic file formats expect.
# Write it to the given location as text.
# Return that location.
#____________________CODE_____________________________________
def save_raw(features, output_path):
    feature_collection={'type': 'FeatureCollection',
                         'features': features
                        }
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(feature_collection, f)
        return output_path


#********************************PSEUDOCODE******************************************
# Ask how many records should exist.
# Download all of them.

# If the number downloaded does not match the number expected,
#     report both figures as a warning — but continue.

# Build a filename containing today's date.
# Save the records to it.
# Report how many were saved and where.

#____________________CODE_____________________________________
def main():
    total=get_total_count()
    features = fetch_all_features()

    if len(features) !=total:
        print(f"Count mismatch: Expected {total}, received {len(features)} ")
        

    path = f"data/raw/ohio_biosolids_{date.today().isoformat()}.geojson"
    save_raw(features, path)
    print(f"Saved {len(features)} features to {path}")

if __name__ == "__main__":
    main()