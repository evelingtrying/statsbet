"""Desktop setup for the private LAN mode; no console input required."""
import secrets
import socket


def lan_address():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(('192.0.2.1', 80))
            return sock.getsockname()[0]
    except OSError:
        return None


def ask_password(ip):
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title('StatsBet — доступ с телефона')
    root.resizable(False, False)
    root.attributes('-topmost', True)
    frame = ttk.Frame(root, padding=22)
    frame.grid(sticky='nsew')
    ttk.Label(frame, text='StatsBet · Подключение iPhone', font=('Segoe UI', 16, 'bold')).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0,12))
    ttk.Label(frame, text='Логин: statsbet\nПароль: готовый случайный пароль или ваш (от 12 символов).', wraplength=420).grid(row=1, column=0, columnspan=2, sticky='w')
    password = tk.StringVar(value=secrets.token_urlsafe(15))
    entry = ttk.Entry(frame, textvariable=password, width=36, font=('Segoe UI', 12))
    entry.grid(row=2, column=0, sticky='ew', pady=8)
    def copy(value):
        root.clipboard_clear()
        root.clipboard_append(value)
        root.update_idletasks()
    ttk.Button(frame, text='Копировать', command=lambda: copy(password.get())).grid(row=2, column=1, padx=(8,0))
    address = f'http://{ip}:8765/coupons' if ip else 'IPv4 компьютера:8765/coupons (см. ipconfig)'
    ttk.Label(frame, text='Адрес для Safari (после запуска):').grid(row=3, column=0, columnspan=2, sticky='w', pady=(8,0))
    addr = ttk.Entry(frame, width=42)
    addr.insert(0,address)
    addr.configure(state='readonly')
    addr.grid(row=4, column=0, sticky='ew', pady=6)
    if ip:
        ttk.Button(frame, text='Копировать', command=lambda: copy(address)).grid(row=4,column=1,padx=(8,0))
    ttk.Label(frame, text='Только доверенная домашняя сеть Wi-Fi. HTTP без шифрования.\nНе открывайте порт на роутере.', wraplength=420).grid(row=5,column=0,columnspan=2,sticky='w',pady=8)
    error = tk.StringVar()
    ttk.Label(frame,textvariable=error,foreground='#b42318',wraplength=420).grid(row=6,column=0,columnspan=2,sticky='w')
    result = []
    def submit(event=None):
        value = password.get()
        if len(value)<12 or not value.isascii() or not all(33<=ord(c)<=126 for c in value):
            error.set('Введите от 12 символов: латинские буквы, цифры или знаки без пробелов.')
            return
        result.append(value)
        root.destroy()
    ttk.Button(frame,text='Запустить StatsBet',command=submit).grid(row=7,column=0,sticky='ew',pady=(12,0))
    ttk.Button(frame,text='Отмена',command=root.destroy).grid(row=7,column=1,padx=(8,0),pady=(12,0))
    root.bind('<Return>',submit)
    root.bind('<Escape>',lambda e: root.destroy())
    root.after(100,entry.focus_set)
    root.mainloop()
    return result[0] if result else None
