import requests
from bs4 import BeautifulSoup
import time
import webbrowser
import sys
from datetime import datetime


# --- 配置信息 ---
BASE_URL = "https://toronto.rsvsys.jp/reservations/calendar"
AJAX_URL = "https://toronto.rsvsys.jp/ajax/reservations/calendar"

# --- 模式设置 ---
# "TEST": Event 14 (Plan 1)
# "PROD": Event 16 (Plan 20)
MODE = "PROD"  # 修改此处切换模式: "TEST" 或 "PROD"
AUTO_BOOK = True # 是否自动提交预约
TARGET_DATE = "2026/04/01" # 指定日期 (YYYY/MM/DD), 如果设置了此日期，通过直接请求该日期来跳过月历扫描。留空则扫描所有月份。

# 配置映射
CONFIG_MAP = {
    "TEST": {"event": "14", "plan": "1"},
    "PROD": {"event": "16", "plan": "20"}
}

CURRENT_CONFIG = CONFIG_MAP.get(MODE, CONFIG_MAP["TEST"])

# 初始 Payload
DATA_TEMPLATE = {
    "category": "event",
    "event": CURRENT_CONFIG["event"],
    "plan": CURRENT_CONFIG["plan"],
    "search": "exec"
}

# 用户预填信息 (Test)
USER_INFO = {
    "users[addition_values][4][0]": "Chen",
    "users[addition_values][4][1]": "Jinyi",
    "users[addition_values][6][0]": "647",
    "users[addition_values][6][1]": "989",
    "users[addition_values][6][2]": "2621",
    "users[mail]": "joeychen530@gmail.com",
    "users[mail_confirm]": "joeychen530@gmail.com",
    "users[addition_values][16]": "",
    "users[addition_values][17]": ""
}

def check_appointment():
    # 1. 创建 Session 对象，它会自动处理后续请求的 Cookie
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": BASE_URL
    })

    try:
        # 2. 访问主页以获取初始 Cookie 和隐藏的 CSRF Token
        print(f"[{MODE}] 正在初始化连接并获取 Token...")
        response = session.get(BASE_URL)
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # 寻找页面中的 csrfToken (通常In input 标签或 meta 标签中)
        csrf_token = ""
        # 尝试多种可能的 CSRF 字段名
        token_input = soup.find('input', {'name': '_csrfToken'}) or \
                      soup.find('input', {'name': 'csrfToken'}) or \
                      soup.find('input', {'name': 'data[_Token][key]'})
        
        if token_input:
            csrf_token = token_input.get('value')
        
        # 寻找额外需要的 Token Fields
        token_fields = ""
        token_unlocked = ""
        
        input_fields = soup.find('input', {'name': '_Token[fields]'})
        if input_fields:
            token_fields = input_fields.get('value')
            
        input_unlocked = soup.find('input', {'name': '_Token[unlocked]'})
        if input_unlocked:
            token_unlocked = input_unlocked.get('value')

        if not csrf_token:
            print("未能提取到 CSRF Token，请检查网页结构。")
            return

        payload = DATA_TEMPLATE.copy()
        payload['_csrfToken'] = csrf_token

        # --- A. Direct Date Check (Fast Mode) ---
        if TARGET_DATE:
            print(f"[{MODE}] Fast Mode Active: Checking {TARGET_DATE} directly...")
            daily_payload = {
                "_method": "POST",
                "_csrfToken": csrf_token,
                "event": payload['event'],
                "plan": payload['plan'],
                "date": TARGET_DATE,
                "disp_type": "day",
                "_Token[fields]": token_fields,
                "_Token[unlocked]": token_unlocked,
                "search": "exec"
            }

            daily_res = session.post(AJAX_URL, data=daily_payload)
            if daily_res.status_code == 200:
                try:
                    d_json = daily_res.json()
                    d_html = d_json.get('html', '')
                    d_soup = BeautifulSoup(d_html, 'html.parser')
                    
                    available_links = d_soup.find_all('a', class_='js_move_reserve')
                    found_slot = False
                    for link in available_links:
                        l_img = link.find('img')
                        if l_img:
                            l_src = l_img.get('src', '')
                            if "icon_circle" in l_src or "icon_triangle" in l_src:
                                time_from = link.get('data-time_from')
                                link_href = link.get('href')
                                full_link = f"{BASE_URL.rsplit('/', 2)[0]}{link_href}"
                                
                                print(f"!!! 确认可用: {TARGET_DATE} @ {time_from} !!!")
                                print(f"准备自动预约: {full_link}")
                                found_slot = True
                                
                                if AUTO_BOOK:
                                    proceed_to_booking(session, full_link)
                                else:
                                    print(f"自动预约已禁用。请手动预约：{full_link}")
                                return 
                    
                    if not found_slot:
                        print(f"[{TARGET_DATE}] 暂无可用时段。")
                except Exception as e_d:
                    print(f"  -> 解析每日数据失败: {e_d}")
            else:
                print(f"Direct check failed. Status: {daily_res.status_code}")
                
            # If target date check finishes (and no slot found), we return/finish 
            # instead of falling back to month scan? The user wants to save time.
            print("Direct check completed.")
            return

        # --- B. Standard Month Scan ---
        # --- 循环检查 个月 ---
        for i in range(3):
            month_label = f"Month {i+1}"
            if 'date' in payload:
                print(f"[{month_label}] 正在查询 {payload['date']} (Event {payload['event']}, Plan {payload['plan']}) ...")
            else:
                print(f"[{month_label}] 正在查询当前月 (Event {payload['event']}, Plan {payload['plan']}) ...")

            ajax_response = session.post(AJAX_URL, data=payload)

            if ajax_response.status_code != 200:
                print(f"[{month_label}] 请求失败，状态码: {ajax_response.status_code}")
                break # 停止后续月份检查

            try:
                response_json = ajax_response.json()
                html_content = response_json.get('html', '')
            except ValueError:
                print(f"[{month_label}] 响应不是有效的 JSON 格式")
                break

            if not html_content:
                print(f"[{month_label}] 返回的 HTML 内容为空")
                break

            soup_cal = BeautifulSoup(html_content, 'html.parser')
            
            # --- A. 检查本月可用性 ---
            time_cells = soup_cal.find_all(['p', 'a'], class_='c_cal_time_cell')
            
            for cell in time_cells:
                img = cell.find('img')
                if img:
                    src = img.get('src', '')
                    if "icon_circle" in src or "icon_triangle" in src:
                        # 提取日期
                        date_val = cell.get('data-date')
                        print(f"发现可能日期: {date_val} ({src}) - 正在进一步检查...")
                        
                        # --- 发起每日查询 (Drill Down) ---
                        # 注意：Daily check 需要当前页面的 Token
                        current_token_fields = soup_cal.find('input', {'name': '_Token[fields]'})
                        current_token_unlocked = soup_cal.find('input', {'name': '_Token[unlocked]'})
                        
                        daily_fields = current_token_fields.get('value') if current_token_fields else token_fields
                        daily_unlocked = current_token_unlocked.get('value') if current_token_unlocked else token_unlocked

                        if date_val:
                            daily_payload = {
                                "_method": "POST",
                                "_csrfToken": csrf_token,
                                "event": payload['event'],
                                "plan": payload['plan'],
                                "date": date_val,
                                "disp_type": "day",
                                "_Token[fields]": daily_fields, # Use fresh token
                                "_Token[unlocked]": daily_unlocked,
                                "search": "exec"
                            }
                            
                            # print(f"  -> 正在获取 {date_val} 的详细时间段...")
                            daily_res = session.post(AJAX_URL, data=daily_payload)
                            
                            if daily_res.status_code == 200:
                                try:
                                    d_json = daily_res.json()
                                    d_html = d_json.get('html', '')
                                    d_soup = BeautifulSoup(d_html, 'html.parser')
                                    
                                    available_links = d_soup.find_all('a', class_='js_move_reserve')
                                    for link in available_links:
                                        l_img = link.find('img')
                                        if l_img:
                                            l_src = l_img.get('src', '')
                                            if "icon_circle" in l_src or "icon_triangle" in l_src:
                                                time_from = link.get('data-time_from')
                                                link_href = link.get('href')
                                                full_link = f"{BASE_URL.rsplit('/', 2)[0]}{link_href}"
                                                
                                                print(f"!!! 确认可用: {date_val} @ {time_from} !!!")
                                                print(f"准备自动预约: {full_link}")
                                                
                                                if AUTO_BOOK:
                                                    proceed_to_booking(session, full_link)
                                                else:
                                                    print(f"自动预约已禁用。请手动预约：{full_link}")
                                                return 
                                except Exception as e_d:
                                    print(f"  -> 解析每日数据失败: {e_d}")

            # --- B. 准备下一月 ---
            next_btn = soup_cal.find('a', class_='next01')
            if next_btn:
                next_date = next_btn.get('data-date')
                if next_date:
                    # 更新 payload 用于下一次循环
                    payload['date'] = next_date
                    payload['disp_type'] = 'month'
                    
                    # 提取当前响应中的新 Token (如果有) 以便用于"下一页"请求
                    # 通常翻页也需要验证 TokenFields
                    new_fields = soup_cal.find('input', {'name': '_Token[fields]'})
                    if new_fields:
                        payload['_Token[fields]'] = new_fields.get('value')
                    
                    new_unlocked = soup_cal.find('input', {'name': '_Token[unlocked]'})
                    if new_unlocked:
                        payload['_Token[unlocked]'] = new_unlocked.get('value')
                        
                    # sleep briefly to be polite
                    time.sleep(1)
                    continue
            
            # 如果没有 next 按钮，或者出错，跳出循环
            break
            
        print("本次检查结束 (3 months checked).")

    except Exception as e:
        print(f"运行出错: {e}")

def proceed_to_booking(session, link_url):
    """
    自动填写并提交预约表单
    """
    try:
        print("Scraping booking form page...")
        # 1. 访问预约页面获取新的 Token
        res = session.get(link_url)
        soup = BeautifulSoup(res.text, 'html.parser')
        
        csrf_token_input = soup.find('input', {'name': '_csrfToken'})
        if not csrf_token_input:
            print("Form page token missing! (Session might be invalid)")
            return
        
        csrf_token = csrf_token_input.get('value')
        token_fields = soup.find('input', {'name': '_Token[fields]'}).get('value')
        token_unlocked = soup.find('input', {'name': '_Token[unlocked]'}).get('value')

        # 2. 构造提交数据
        payload = USER_INFO.copy()
        payload['_method'] = "POST"
        payload['_csrfToken'] = csrf_token
        payload['_Token[fields]'] = token_fields
        payload['_Token[unlocked]'] = token_unlocked
        
        # 3. 提交表单 (Review Page)
        post_url = "https://toronto.rsvsys.jp/reservations/user/guest"
        print("Submitting reservation data (Step 1)...")
        review_res = session.post(post_url, data=payload)
        
        # 4. 自动确认 (Final Confirm)
        if "Confirmation of Your Appointment" in review_res.text:
            print("Reached review page. Proceeding to final confirmation...")
            
            # 提取 Review 页面中的新 Token
            soup_rev = BeautifulSoup(review_res.text, 'html.parser')
            conf_csrf = soup_rev.find('input', {'name': '_csrfToken'}).get('value')
            conf_fields = soup_rev.find('input', {'name': '_Token[fields]'}).get('value')
            conf_unlocked = soup_rev.find('input', {'name': '_Token[unlocked]'}).get('value')
            
            conf_payload = {
                "_method": "POST",
                "_csrfToken": conf_csrf,
                "_Token[fields]": conf_fields,
                "_Token[unlocked]": conf_unlocked
                # 通常确认页不需要再次提交用户数据，Session 会保持
            }
            
            conf_url = "https://toronto.rsvsys.jp/reservations/conf"
            print("Submitting final confirmation (Step 2)...")
            final_res = session.post(conf_url, data=conf_payload)
            
            # 保存最终结果
            filename = "booking_success.html"
            content = final_res.text
            # 注入 Base URL 以修复 CSS 显示
            if "<head>" in content:
                content = content.replace("<head>", "<head><base href='https://toronto.rsvsys.jp/'>")
            
            with open(filename, "w", encoding="utf-8") as f:
                f.write(content)
                
            print(f"Booking Completed! Status: {final_res.status_code}")
            # print("Opening success page in browser...")
            # webbrowser.open(filename)
            sys.exit(0)

        else:
            # 如果没跳到确认页，可能是填写有误，保存当前页面查看
            print("Did not reach review page. Saving current state...")
            filename = "booking_error.html"
            content = review_res.text
            if "<head>" in content:
                content = content.replace("<head>", "<head><base href='https://toronto.rsvsys.jp/'>")
                
            with open(filename, "w", encoding="utf-8") as f:
                f.write(content)
            # webbrowser.open(filename)
            sys.exit(1)

    except Exception as e:
        print(f"Booking failed: {e}")


if __name__ == "__main__":
    # 循环监控，每 60 秒检查一次
    while True:
        check_appointment()
        print("等待下一次检查...\n")
        if datetime.hour == 18 and datetime.minute == 59:
            check_appointment()
            time.sleep(5)
        elif datetime.hour == 19 and datetime.minute == 2:
            break
        else:
            time.sleep(60)