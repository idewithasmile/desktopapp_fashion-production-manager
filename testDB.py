import psycopg2

conn = psycopg2.connect(
    host="127.0.0.1",   # hoặc "localhost"
    port=,          # port đúng với Docker
    database="",
    user="",
    password=""
)
print("Kết nối thành công!")
conn.close()