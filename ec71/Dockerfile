FROM python:3.13-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends openssl && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /
RUN pip install --no-cache-dir --only-binary :all: -r /requirements.txt
COPY .fontes/ponte /ponte
COPY .fontes/python-kasa/kasa /ponte/.vendor/python-kasa/kasa
COPY .fontes/ponte/vendor/tpaptransport.py /ponte/.vendor/python-kasa/kasa/transports/tpaptransport.py
RUN d=/ponte/.vendor/python-kasa/python_kasa-0.0.0.dist-info && mkdir $d \
 && printf 'Metadata-Version: 2.1\nName: python-kasa\nVersion: 0.0.0\n' > $d/METADATA
COPY testar.py nuvem.py ca-tplink.pem /ponte/
WORKDIR /ponte
ENTRYPOINT ["python", "-I", "/ponte/testar.py"]
