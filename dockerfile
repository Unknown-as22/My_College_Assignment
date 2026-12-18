FROM python:3.14.3
#create a folder in the container
WORKDIR /GEA
# telling the container to put the file in the created folder.           
COPY . .
RUN pip install -r requirements.txt
ENV DISPLAY=host.docker.internal:0.0
CMD ["python", "Greenfield Environmental Agency (GEA).py", "updated_validation.py"]

