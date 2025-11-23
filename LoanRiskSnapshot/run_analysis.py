import sqlite3
import csv
import os
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'loans.db')
DATA_DIR = os.path.join(BASE_DIR, 'data')
OUTPUT_DIR = os.path.join(BASE_DIR, 'output')
DISBURSALS_FILE = os.path.join(DATA_DIR, 'disbursals.csv')
PAYMENTS_FILE = os.path.join(DATA_DIR, 'payments.csv')

def setup_directories():
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

def load_csv_to_db(conn, csv_path, table_name):
    print(f"Loading {csv_path} into {table_name}...")
    cursor = conn.cursor()
    
    with open(csv_path, 'r', newline='') as f:
        reader = csv.reader(f)
        headers = next(reader)
        
        
        columns = ', '.join([f"{h} TEXT" for h in headers]) 
        cursor.execute(f"DROP TABLE IF EXISTS {table_name}")
        cursor.execute(f"CREATE TABLE {table_name} ({columns})")
        
        
        placeholders = ', '.join(['?'] * len(headers))
        cursor.executemany(f"INSERT INTO {table_name} VALUES ({placeholders})", reader)
    conn.commit()

def run_query_and_save(conn, query, output_filename):
    cursor = conn.cursor()
    cursor.execute(query)
    rows = cursor.fetchall()
    headers = [description[0] for description in cursor.description]

    output_path = os.path.join(OUTPUT_DIR, output_filename)
    with open(output_path, 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)
    
    return headers, rows

def generate_html_table(headers, rows):
    html = "<table class='table'><thead><tr>"
    for h in headers:
        html += f"<th>{h}</th>"
    html += "</tr></thead><tbody>"
    for row in rows:
        html += "<tr>"
        for cell in row:
            html += f"<td>{cell}</td>"
        html += "</tr>"
    html += "</tbody></table>"
    return html

def main():
    setup_directories()
    conn = sqlite3.connect(DB_PATH)
    
    try:
        load_csv_to_db(conn, DISBURSALS_FILE, 'disbursals')
        load_csv_to_db(conn, PAYMENTS_FILE, 'payments')
        
      
        portfolio_query = """
        SELECT 
            COUNT(loan_id) as total_loans,
            SUM(CAST(amount AS REAL)) as total_disbursed,
            ROUND(AVG(CAST(amount AS REAL)), 2) as avg_loan_size
        FROM disbursals;
        """
        p_headers, p_rows = run_query_and_save(conn, portfolio_query, 'portfolio_summary.csv')
        
     
        delinquency_query = """
        WITH payment_summary AS (
            SELECT loan_id, SUM(CAST(amount AS REAL)) as total_paid
            FROM payments
            GROUP BY loan_id
        )
        SELECT 
            d.loan_id,
            d.customer_name,
            CAST(d.amount AS REAL) as disbursed_amount,
            COALESCE(p.total_paid, 0) as total_paid,
            (CAST(d.amount AS REAL) - COALESCE(p.total_paid, 0)) as current_balance,
            CASE 
                WHEN (CAST(d.amount AS REAL) - COALESCE(p.total_paid, 0)) <= 0 THEN 0
                ELSE CAST(julianday('2023-05-01') - julianday(d.disbursed_date) AS INTEGER)
            END as days_since_disbursement
        FROM disbursals d
        LEFT JOIN payment_summary p ON d.loan_id = p.loan_id
        WHERE (CAST(d.amount AS REAL) - COALESCE(p.total_paid, 0)) > 0
        ORDER BY days_since_disbursement DESC;
        """
        d_headers, d_rows = run_query_and_save(conn, delinquency_query, 'delinquency.csv')
      
        risk_query = """
        WITH payment_summary AS (
            SELECT loan_id, SUM(CAST(amount AS REAL)) as total_paid
            FROM payments
            GROUP BY loan_id
        )
        SELECT 
            d.loan_id,
            d.customer_name,
            (CAST(d.amount AS REAL) - COALESCE(p.total_paid, 0)) as current_balance,
            CAST(julianday('2023-05-01') - julianday(d.disbursed_date) AS INTEGER) as days_open,
            ROUND((CAST(julianday('2023-05-01') - julianday(d.disbursed_date) AS INTEGER)) * 
                  ((CAST(d.amount AS REAL) - COALESCE(p.total_paid, 0)) * 1.0 / CAST(d.amount AS REAL)), 2) as risk_score
        FROM disbursals d
        LEFT JOIN payment_summary p ON d.loan_id = p.loan_id
        WHERE (CAST(d.amount AS REAL) - COALESCE(p.total_paid, 0)) > 0
        ORDER BY risk_score DESC
        LIMIT 50;
        """
        r_headers, r_rows = run_query_and_save(conn, risk_query, 'at_risk_loans.csv')
        
 
        html_content = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Loan Risk Snapshot</title>
            <style>
                body {{ font-family: sans-serif; margin: 20px; }}
                h1 {{ color: #2c3e50; }}
                h2 {{ color: #34495e; margin-top: 30px; }}
                table {{ border-collapse: collapse; width: 100%; margin-bottom: 20px; }}
                th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
                th {{ background-color: #f2f2f2; }}
                tr:nth-child(even) {{ background-color: #f9f9f9; }}
                .summary {{ background-color: #e8f6f3; padding: 15px; border-radius: 5px; }}
            </style>
        </head>
        <body>
            <h1>Loan Risk Snapshot</h1>
            <div class="summary">
                <p><strong>Report Date:</strong> {datetime.now().strftime('%Y-%m-%d')}</p>
                <p>This report provides a snapshot of the loan portfolio health. 
                   The <strong>Portfolio Summary</strong> gives a high-level view of exposure. 
                   The <strong>Delinquency Table</strong> tracks unpaid balances and aging. 
                   The <strong>At-Risk Loans</strong> list prioritizes collections based on a risk score derived from tenure and remaining balance percentage.</p>
            </div>

            <h2>1. Portfolio Summary</h2>
            {generate_html_table(p_headers, p_rows)}

            <h2>2. Delinquency Table (Top 10)</h2>
            {generate_html_table(d_headers, d_rows[:10])}

            <h2>3. Top At-Risk Loans (Top 10)</h2>
            {generate_html_table(r_headers, r_rows[:10])}
        </body>
        </html>
        """
        
        with open(os.path.join(OUTPUT_DIR, 'report.html'), 'w') as f:
            f.write(html_content)
        print(f"Reports saved to {OUTPUT_DIR}")
        
    finally:
        conn.close()

if __name__ == "__main__":
    main()
