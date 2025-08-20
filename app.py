from flask import Flask, request, render_template, redirect, url_for, session, jsonify
import sqlite3
import random
from datetime import datetime, timedelta
import json
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

app = Flask(__name__)
app.secret_key = 'secure-meeting-scheduler-key-2025'

HIGHER_SCALE_ROLES = [
    'HOD', 'Director of Admin', 'Director of Finance', 'Admin',
    'Vice Chancellor', 'Registrar', 'QA', 'Dean'
]

def init_db():
    conn = sqlite3.connect('meetings.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE, password TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS employees
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, role TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS schedules
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, schedule_data TEXT, created_at TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS feedback
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, feedback TEXT)''')
    sample_employees = [
        ('Dr. xyz', 'HOD'), ('ABC', 'Director of Admin'),
        ('EFG', 'Dean'), ('HIJ', 'Staff'),
        ('KLM', 'Staff'), ('NOP', 'Vice Chancellor'),
        ('PQR', 'Staff'), ('STU', 'HOD'),
        ('Dr. Smith', 'HOD')
    ]
    for name, role in sample_employees:
        try:
            c.execute("INSERT INTO employees (name, role) VALUES (?, ?)", (name, role))
            logging.info(f"Added employee: {name} ({role})")
        except sqlite3.IntegrityError:
            logging.info(f"Employee {name} already exists.")
    conn.commit()
    conn.close()

init_db()

def generate_schedule(data):
    rooms = data.get('rooms', [])
    all_selected_members = data.get('members', [])
    meetings_to_schedule = data.get('meetings', [])
    schedule_date = data.get('schedule_date')

    days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
    time_slots = [
        '09:00-10:00', '10:00-11:00', '11:00-12:00',
        '13:00-14:00', '14:00-15:00', '15:00-16:00', '16:00-17:00'
    ]
    slots_per_day = len(time_slots)
    total_slots_count = slots_per_day * len(days)

    schedule = {room: {day: [None] * slots_per_day for day in days} for room in rooms}
    member_availability = {member: [True] * total_slots_count for member in all_selected_members}
    room_availability = {room: [True] * total_slots_count for room in rooms}

    conn = sqlite3.connect('meetings.db')
    c = conn.cursor()
    c.execute("SELECT name FROM employees WHERE role IN ({})".format(
        ','.join('?' for _ in HIGHER_SCALE_ROLES)), HIGHER_SCALE_ROLES)
    higher_scale_employee_names = [row[0] for row in c.fetchall()]
    conn.close()

    unscheduled_meetings = []
    logging.info(f"Starting schedule generation with rooms: {rooms}, members: {all_selected_members}, meetings: {meetings_to_schedule}")

    meetings_to_schedule.sort(key=lambda x: (int(x['duration']), any(m in higher_scale_employee_names for m in x['members'])), reverse=True)

    for meeting in meetings_to_schedule:
        meeting_name = meeting['name']
        duration_hours = int(meeting['duration'])
        required_slots = duration_hours
        meeting_members = meeting['members']
        preferred_time_start = meeting.get('time', None)

        if not meeting_members:
            logging.warning(f"Meeting '{meeting_name}' has no valid participants.")
            unscheduled_meetings.append(f"{meeting_name} (No valid participants)")
            continue

        placed = False
        if preferred_time_start:
            try:
                start_slot_index_preferred = next(idx for idx, slot_range in enumerate(time_slots) if slot_range.startswith(preferred_time_start))
                if start_slot_index_preferred + required_slots - 1 < slots_per_day:
                    for day in random.sample(days, len(days)):
                        global_start_slot = days.index(day) * slots_per_day + start_slot_index_preferred
                        members_are_free = all(member_availability[member][global_start_slot + i] for member in meeting_members for i in range(required_slots))
                        available_rooms = [r for r in rooms if all(room_availability[r][global_start_slot + i] for i in range(required_slots))]
                        if members_are_free and available_rooms:
                            chosen_room = random.choice(available_rooms)
                            for i in range(required_slots):
                                current_slot = start_slot_index_preferred + i
                                if i == 0:
                                    start_time = time_slots[start_slot_index_preferred].split('-')[0]
                                    end_dt = datetime.strptime(start_time, '%H:%M') + timedelta(hours=duration_hours)
                                    display_time = f"{start_time}-{end_dt.strftime('%H:%M')}"
                                    schedule[chosen_room][day][current_slot] = {
                                        'meeting': meeting_name,
                                        'members': ', '.join(meeting_members),
                                        'time': display_time,
                                        'room': chosen_room,
                                        'duration_slots': required_slots,
                                        'day': day
                                    }
                                else:
                                    schedule[chosen_room][day][current_slot] = {'occupied': True}
                                for member in meeting_members:
                                    member_availability[member][global_start_slot + i] = False
                                room_availability[chosen_room][global_start_slot + i] = False
                            placed = True
                            logging.info(f"Scheduled '{meeting_name}' in '{chosen_room}' on {day} at {preferred_time_start}")
                            break
                    if not placed:
                        logging.warning(f"Could not schedule '{meeting_name}' at {preferred_time_start} due to conflicts")
                        unscheduled_meetings.append(f"{meeting_name} (Conflict at {preferred_time_start})")
                else:
                    logging.warning(f"Preferred time {preferred_time_start} plus {duration_hours} hours exceeds available slots for '{meeting_name}'")
                    unscheduled_meetings.append(f"{meeting_name} (Time exceeds slot limit)")
            except (StopIteration, ValueError) as e:
                logging.error(f"Error with preferred time for '{meeting_name}': {e}")
                unscheduled_meetings.append(f"{meeting_name} (Invalid preferred time: {preferred_time_start})")
        else:
            logging.warning(f"No preferred time specified for '{meeting_name}'")
            unscheduled_meetings.append(f"{meeting_name} (No preferred time)")

    for room in rooms:
        for day in days:
            active_spans = [0] * slots_per_day
            for slot_idx, cell in enumerate(schedule[room][day]):
                if cell and cell.get('meeting'):
                    for i in range(cell.get('duration_slots', 1)):
                        if slot_idx + i < slots_per_day:
                            active_spans[slot_idx + i] = 1
                elif cell and cell.get('occupied'):
                    active_spans[slot_idx] = 1
            for slot_idx in range(slots_per_day):
                if schedule[room][day][slot_idx] is None and active_spans[slot_idx] == 0:
                    schedule[room][day][slot_idx] = {
                        'meeting': 'Free',
                        'members': 'None',
                        'time': time_slots[slot_idx],
                        'room': room
                    }

    final_schedule_output = {
        'rooms': rooms,
        'days': days,
        'time_slots': time_slots,
        'schedule_data': schedule,
        'unscheduled_meetings': unscheduled_meetings,
        'schedule_date': schedule_date
    }
    logging.info(f"Final schedule: {final_schedule_output}")
    return final_schedule_output

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        conn = sqlite3.connect('meetings.db')
        c = conn.cursor()
        try:
            c.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, password))
            conn.commit()
            logging.info(f"User '{username}' registered successfully.")
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            logging.warning(f"Registration failed: Username '{username}' already exists.")
            return render_template('register.html', error="Username already exists!")
        finally:
            conn.close()
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        conn = sqlite3.connect('meetings.db')
        c = conn.cursor()
        c.execute("SELECT * FROM users WHERE username = ? AND password = ?", (username, password))
        user = c.fetchone()
        conn.close()
        if user:
            session['user_id'] = user[0]
            logging.info(f"User '{username}' logged in successfully.")
            return redirect(url_for('schedule_form'))
        logging.warning(f"Login failed for username '{username}': Incorrect credentials.")
    return render_template('login.html', error="Incorrect username or password!")
    return render_template('login.html')

@app.route('/schedule_form', methods=['GET', 'POST'])
def schedule_form():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    conn = sqlite3.connect('meetings.db')
    c = conn.cursor()
    c.execute("SELECT name, role FROM employees ORDER BY name")
    employees = c.fetchall()
    conn.close()

    if request.method == 'POST':
        rooms = [r.strip() for r in request.form.getlist('room_name') if r.strip()]
        schedule_date_str = request.form['schedule_date']

        try:
            schedule_datetime_obj = datetime.strptime(schedule_date_str, '%Y-%m-%d')
            formatted_schedule_date = schedule_datetime_obj.strftime('%A, %B %d, %Y')
        except ValueError:
            logging.error(f"Invalid date format received: {schedule_date_str}")
            formatted_schedule_date = schedule_date_str

        meetings_raw = []
        meeting_names = request.form.getlist('meeting_name')
        meeting_durations = request.form.getlist('meeting_duration')
        meeting_times = request.form.getlist('meeting_time')

        for i in range(len(meeting_names)):
            name = meeting_names[i].strip()
            duration = meeting_durations[i].strip()
            time = meeting_times[i].strip() if i < len(meeting_times) else None
            selected_meeting_members = request.form.getlist(f'meeting_members_{i}')
            logging.info(f"Processing meeting {i}: name={name}, duration={duration}, members={selected_meeting_members}, time={time}")

            if name and duration and selected_meeting_members:
                try:
                    duration_int = int(duration)
                    if duration_int <= 0:
                        logging.warning(f"Meeting '{name}' has invalid duration (<=0).")
                        continue
                    meetings_raw.append({
                        'name': name,
                        'duration': duration_int,
                        'members': selected_meeting_members,
                        'time': time
                    })
                except ValueError:
                    logging.error(f"Invalid duration format '{duration}' for '{name}'")
                except Exception as e:
                    logging.error(f"Error processing '{name}': {e}")
            elif name or duration or selected_meeting_members:
                logging.info(f"Skipping incomplete entry: {name}, {duration}, {selected_meeting_members}")

        all_selected_members = set()
        for meeting in meetings_raw:
            all_selected_members.update(meeting['members'])

        data = {
            'rooms': rooms,
            'members': list(all_selected_members),
            'meetings': meetings_raw,
            'schedule_date': schedule_date_str
        }
        logging.info(f"Schedule data: {data}")

        schedule_result = generate_schedule(data)
        
        conn = sqlite3.connect('meetings.db')
        c = conn.cursor()
        try:
            c.execute("INSERT INTO schedules (user_id, schedule_data, created_at) VALUES (?, ?, ?)",
                      (session['user_id'], json.dumps(schedule_result), datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
            conn.commit()
            logging.info(f"Schedule saved for user {session['user_id']}")
        except Exception as e:
            conn.rollback()
            logging.error(f"Failed to save schedule: {e}")
        finally:
            conn.close()
        
        return render_template('schedule.html',
                               schedule_data=schedule_result['schedule_data'],
                               rooms=schedule_result['rooms'],
                               days=schedule_result['days'],
                               time_slots=schedule_result['time_slots'],
                               unscheduled_meetings=schedule_result['unscheduled_meetings'],
                               schedule_date=formatted_schedule_date)
    
    return render_template('schedule_form.html', employees=employees)

@app.route('/history')
def history():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    conn = sqlite3.connect('meetings.db')
    c = conn.cursor()
    c.execute("SELECT id, schedule_data, created_at FROM schedules WHERE user_id = ? ORDER BY created_at DESC", (session['user_id'],))
    
    history_records = []
    for record_id, schedule_json, created_at in c.fetchall():
        try:
            schedule_data = json.loads(schedule_json)
            raw_schedule_date = schedule_data.get('schedule_date')
            formatted_history_date = 'N/A'
            if raw_schedule_date and raw_schedule_date != 'N/A':
                try:
                    dt_obj = datetime.strptime(raw_schedule_date, '%Y-%m-%d')
                    formatted_history_date = dt_obj.strftime('%A, %B %d, %Y')
                except ValueError:
                    logging.error(f"Error formatting date '{raw_schedule_date}' for history record {record_id}")
            history_records.append({
                'id': record_id,
                'schedule': schedule_data.get('schedule_data', {}),
                'rooms': schedule_data.get('rooms', []),
                'days': schedule_data.get('days', []),
                'time_slots': schedule_data.get('time_slots', []),
                'unscheduled_meetings': schedule_data.get('unscheduled_meetings', []),
                'created_at': created_at,
                'schedule_date': formatted_history_date
            })
        except json.JSONDecodeError:
            logging.error(f"Error decoding JSON for schedule ID {record_id} in history")
            history_records.append({
                'id': record_id,
                'schedule': {},
                'rooms': [], 'days': [], 'time_slots': [], 'unscheduled_meetings': ['Error loading schedule data'],
                'created_at': created_at,
                'schedule_date': 'N/A'
            })
    conn.close()
    return render_template('history.html', history=history_records)

@app.route('/feedback', methods=['GET', 'POST'])
def feedback():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if request.method == 'POST':
        feedback_text = request.form['feedback']
        conn = sqlite3.connect('meetings.db')
        c = conn.cursor()
        try:
            c.execute("INSERT INTO feedback (user_id, feedback) VALUES (?, ?)", (session['user_id'], feedback_text))
            conn.commit()
            logging.info(f"Feedback submitted by user ID {session['user_id']}.")
            return redirect(url_for('schedule_form'))
        except Exception as e:
            conn.rollback()
            logging.error(f"Failed to submit feedback for user ID {session['user_id']}: {e}")
        finally:
            conn.close()
    return render_template('feedback.html')

@app.route('/logout')
def logout():
    user_id = session.pop('user_id', None)
    if user_id:
        logging.info(f"User ID {user_id} logged out.")
    return redirect(url_for('index'))

if __name__ == '__main__':
    app.run(debug=True)