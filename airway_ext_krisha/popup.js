// Bump to invalidate results cached by older versions of the extension
const CACHE_VERSION = 3;

document.addEventListener('DOMContentLoaded', async function () {
  const hasSavedResult = await displaySavedResult();
  document.getElementById('viewReport').addEventListener('click', viewReport);

  if (!hasSavedResult) {
    fetchData();
  }
  document.getElementById('findObjects').addEventListener('click', findInfrastructure);
});

function fetchData() {
  try {
    chrome.tabs.query({active: true, currentWindow: true}, function (tabs) {
      const activeTab = tabs[0];
      if (!activeTab || !/^https:\/\/(www\.)?krisha\.kz\//.test(activeTab.url || '')) {
        document.getElementById('result').innerHTML = '<p>Откройте объявление на krisha.kz и нажмите AirWay ещё раз</p>';
        return;
      }

      // Clear stored image data when a new listing is accessed
      chrome.storage.local.remove('reportImageData', function () {
        console.log('Cleared stored report image data');
      });

      // Fetch the HTML content of the active tab
     chrome.scripting.executeScript(
        {
          target: { tabId: activeTab.id },
          func: () => document.documentElement.outerHTML
        },
        (results) => {
          if (chrome.runtime.lastError || !results || !results[0]) {
            console.error('Error executing script:', chrome.runtime.lastError);
            document.getElementById('result').innerHTML = '<p>Не удалось прочитать страницу. Обновите её и попробуйте ещё раз</p>';
            return;
          }
          const htmlContent = results[0].result;
          const parsedData = parseDataFromHTML(htmlContent);
          if(parsedData.coords){
            console.log('Parsed data:', parsedData);
            fetch(`${API_BASE}/analyze/krisha`, {
              method: 'POST',
              headers: {
                'Content-Type': 'application/json',
              },
              body: JSON.stringify({ url: activeTab.url, coords: parsedData.coords}), // Include HTML content in the body
            })
            .then(async response => {
              if (!response.ok) {
                const body = await response.text().catch(() => '');
                throw new Error(`HTTP ${response.status}: ${body.slice(0, 120)}`);
              }
              return response.json();
            })
            .then(data => {
              data.city = parsedData.city;  // Add city data to the response data
              console.log('Response data:', data);
              displayResult(data);
              saveResult(activeTab.url, data);  // Save the result to chrome.storage.local
              // Show the infrastructure section (data is available only for Almaty)
              if (data.city === 'Almaty') {
                document.querySelector('.infrastructure-section').classList.remove('hidden');
              }
              if(data.city === 'Almaty'){
                fetchReportImage(data);
              }
            })
            .catch(error => {
              console.error('Fetch error:', error);
              const detail = `${error.message} · lat=${parsedData.coords.lat}, lon=${parsedData.coords.lon}`;
              document.getElementById('result').innerHTML = '<p>Возникла ошибка, попробуйте еще раз</p>' +
                '<p style="font-size:11px;color:#999;word-break:break-all">' + detail.replace(/</g, '&lt;') + '</p>';
            });
          } else {
            document.getElementById('result').innerHTML = '<p>Перейдите на страницу объявления для получения отчета</p>';
          }
        }
      );
    });
  } catch (error) {
    console.error('Error in fetchData:', error);
  }

}

function fetchReportImage(data_dict) {
  fetch(`${API_BASE}/get_krisha_report`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ data: data_dict }),
  })
  .then(response => {
    if (!response.ok) {
      throw new Error('Network response was not ok');
    }

    return response.json();
  })
  .then(data => {
    if (data.report_image) {
      // Store the report image data for later use
      chrome.storage.local.set({ reportImageData: data.report_image }, () => {
        document.getElementById('result').innerHTML += '<p>Отчет готов, нажмите на кнопку ниже</p>';
      });

    } else {
      document.getElementById('result').innerHTML += '<p>No image data received</p>';
    }
  })
  .catch(error => {
    console.error('Fetch error:', error);
    document.getElementById('result').innerHTML += '<p>Запрос не был обработан</p>';
  });
}

function parseDataFromHTML(html) {
  const num = (re) => { const m = html.match(re); return m ? parseFloat(m[1]) : null; };
  const lat = num(/"lat"\s*:\s*"?(-?[\d.]+)/) ?? num(/data-lat="(-?[\d.]+)"/);
  const lon = num(/"lon"\s*:\s*"?(-?[\d.]+)/) ?? num(/"lng"\s*:\s*"?(-?[\d.]+)/) ?? num(/data-lon="(-?[\d.]+)"/);
  const cityMatch = html.match(/"city"\s*:\s*"([^"]+)"/);
  const coords = lat !== null && lon !== null ? { lat, lon } : null;
  let city = cityMatch ? cityMatch[1] : null;
  // Датчики есть только в Алматы: определяем город и по координатам
  if (coords && coords.lat > 43.0 && coords.lat < 43.45 && coords.lon > 76.6 && coords.lon < 77.2) {
    city = 'Almaty';
  } else if (city === 'Алматы') {
    city = 'Almaty';
  }
  return { coords, city };
}

function displayResult(data) {
  // Extract required properties
  const { aq_index_color, aq_index_numeric, num_of_ev_chargers, num_of_parks, city } = data;

  // Convert color array to RGB format
  const colorRgb = `rgb(${aq_index_color.join(', ')})`;

  // Conditionally include the air quality index if the city is Алматы
  const airQualityHtml = city === 'Almaty' ? `
    <div style="margin-top: 8px; margin-bottom: 8px">
      <img src="./assets/images/air_q.png" alt="Air Pollution Icon" style="width: 32px; height: 32px; transform: translateY(5px)" />
      <strong style="font-size: 22px">Загрязненность воздуха: <span style="color: ${colorRgb}; font-size: 22px">${aq_index_numeric}</span></strong> 
    </div>` : '<p style="font-size:14px;color:#666">Данные о воздухе есть только для Алматы</p>';

  if (city !== 'Almaty') {
    document.getElementById('result').innerHTML =
      '<p style="font-size:16px">AirWay пока работает только по Алматы: данные о воздухе и объектах рядом собраны для этого города.</p>';
    return;
  }

  const resultHtml = `
    <ul style="width: 300px">
      ${airQualityHtml}
      <div style="margin-top: 8px; margin-bottom: 8px">
        <img src="./assets/images/parks.png" alt="Park Icon" style="width: 32px; height: 32px; transform: translateY(5px)" />
        <strong style="font-size: 22px">Парки рядом (800 м): <span style="color: green; font-weight: bold;">${num_of_parks ?? 'н/д'}</span></strong> 
      </div>
      <div style="margin-top: 8px; margin-bottom: 8px">
        <img src="./assets/images/ev_charger.png" alt="EV Charger Icon" style="width: 32px; height: 32px; transform: translateY(5px)" />
        <strong style="font-size: 22px">Зарядки для электромобилей (500 м): <span style="color: green; font-weight: bold;">${num_of_ev_chargers ?? 'н/д'}</span></strong> 
      </div>
    </ul>
  `;
  if (city === 'Almaty') {
    document.getElementById('viewReport').style.display = 'inline-block';
  }

  document.getElementById('result').innerHTML = resultHtml;



}

function saveResult(url, data) {
  const result = {};
  result[url] = Object.assign({}, data, { cacheVersion: CACHE_VERSION, savedAt: Date.now() });
  console.log('Saving result for URL:', url, 'with data:', data);
  chrome.storage.local.set(result, function () {
    if (chrome.runtime.lastError) {
      console.error('Error saving result:', chrome.runtime.lastError);
    } else {
      console.log('Result saved for URL:', url);
      chrome.storage.local.get(url, function (storedResult) {
        console.log('Retrieved stored result to confirm:', storedResult);
      });
    }
  });
}

function displaySavedResult() {
  return new Promise((resolve) => {
    chrome.tabs.query({ active: true, currentWindow: true }, function (tabs) {
      const activeTab = tabs[0];
      const url = activeTab.url;

      chrome.storage.local.get(url, function (result) {
        const saved = result[url];
        const fresh = saved && saved.cacheVersion === CACHE_VERSION &&
          Date.now() - (saved.savedAt || 0) < 24 * 3600 * 1000;
        if (fresh) {
          displayResult(saved);
          // Show the infrastructure section (only for Almaty)
          if (saved.city === 'Almaty') {
            document.querySelector('.infrastructure-section').classList.remove('hidden');
          }
          resolve(true);
        } else {
          // Clear stored image data if URL does not match
          chrome.storage.local.remove('reportImageData', function () {
            console.log('Cleared stored report image data due to URL mismatch');
          });
          resolve(false);
        }
      });
    });
  });
}

function viewReport() {
  chrome.storage.local.get('reportImageData', (result) => {
    if (chrome.runtime.lastError) {
      console.error('Error retrieving report image data:', chrome.runtime.lastError);
      return;
    }

    if (result.reportImageData) {
      const reportImageUrl = `data:image/png;base64,${result.reportImageData}`;
      console.log('Opening report image:', reportImageUrl);
      chrome.tabs.create({ url: reportImageUrl });
    } else {
      console.log('No report image data found');
    }
  });
}

function findInfrastructure() {
  const objectType = document.getElementById('objectType').value;
  const distance = document.getElementById('distance').value;

  chrome.tabs.query({ active: true, currentWindow: true }, function (tabs) {
    const activeTab = tabs[0];

    chrome.scripting.executeScript(
      {
        target: { tabId: activeTab.id },
        func: () => document.documentElement.outerHTML
      },
      (results) => {
        if (chrome.runtime.lastError || !results || !results[0]) {
          console.error('Error executing script:', chrome.runtime.lastError);
          document.getElementById('infrastructureResult').innerHTML = '<p>Error retrieving HTML content</p>';
          return;
        }

        const htmlContent = results[0].result;
        const coords = parseDataFromHTML(htmlContent).coords;

        if (coords) {
          console.log('Coordinates found:', coords);

          fetch(`${API_BASE}/find_objects`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
            },
            body: JSON.stringify({ coords: coords, objectType: objectType, distance: distance }),
          })
          .then(response => {
            if (response.status === 503) {
              return { count: null, unavailable: true };
            }
            if (response.status === 422) {
              return { count: null, outside: true };
            }
            if (!response.ok) {
              throw new Error('Network response was not ok');
            }
            return response.json();
          })
          .then(data => {
            console.log('Infrastructure response data:', data);
            displayInfrastructureResult(data);
          })
          .catch(error => {
            console.error('Fetch error:', error);
            document.getElementById('infrastructureResult').innerHTML = '<p>Ошибка получения информации для отчета</p>';
          });
        } else {
          console.error('Coordinates not found');
          document.getElementById('infrastructureResult').innerHTML = '<p>Перейдите на страницу объявления для получения отчета</p>';
        }
      }
    );
  });
}

function displayInfrastructureResult(data) {
  if (data.outside) {
    document.getElementById('infrastructureResult').innerHTML = '<p>Поиск объектов пока работает только по Алматы</p>';
    return;
  }
  if (data.unavailable) {
    document.getElementById('infrastructureResult').innerHTML = '<p>Данные об объектах временно недоступны</p>';
    return;
  }
  if (!data.count) {
    document.getElementById('infrastructureResult').innerHTML = '<p>Ни один объект не найден</p>';
    return;
  }

  const infrastructureHtml = `
    <p>Найдено: ${data.count}</p>
  `;

  document.getElementById('infrastructureResult').innerHTML = infrastructureHtml;
}
