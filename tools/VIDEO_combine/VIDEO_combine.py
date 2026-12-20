"""
VIDEO COMBINER
using ffmpeg quickly combine videos in a timeline
- increase speed , fix generated videos unfavorable slow motion
- first frame clipping range , useful for img2vid to remove the bad "warmup" starting to move or shifting lighting

VERSION:: 20260323
STATUS:: working
DESCRIPTIONSHORT:: Combine a folder of videos into one timeline video using ffmpeg.
DESCRIPTIONLONG:: Batch-converts, concatenates, and optionally speeds up videos in a
selected folder using ffmpeg, with first-frame clipping to remove img2vid warmup
frames, uniform scaling and padding, and a dark themed Tkinter UI.
NAMESHORT:: VIDEO_combine
NAMELONG:: Video Combiner Tool
"""

# region DOCS
# WORKFLOW:
# - select an input folder containing video files
# - each video is converted to uniform size/framerate in a local temp folder
# - converted videos are concatenated into combined_video.mp4
# - optional speed-up produces final_video.mp4 with atempo audio chaining
# - first frame clipping removes bad img2vid warmup motion or lighting shifts
# endregion

# region IMPORT
import os
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, filedialog
from tqdm import tqdm
# endregion

# region REDIR
# Utility class to redirect tqdm output into the Tkinter text widget.
class TqdmToText:
    def __init__(self, tqdm_output_widget):
        self.tqdm_output_widget = tqdm_output_widget

    def write(self, tqdm_output_text):
        if tqdm_output_text.strip():
            self.tqdm_output_widget.after(0, lambda: (self.tqdm_output_widget.insert("end", tqdm_output_text), self.tqdm_output_widget.see("end")))
    def flush(self):
        pass

# endregion

# region AUDIO
# Helper function to check if a video file has an audio stream.
def has_audio(probe_video_path, combine_ffmpeg_path):
    # Try to locate ffprobe alongside ffmpeg.
    if "ffmpeg.exe" in combine_ffmpeg_path.lower():
        combine_ffprobe_path = combine_ffmpeg_path.lower().replace("ffmpeg.exe", "ffprobe.exe")
    else:
        combine_ffprobe_path = "ffprobe"
    ffprobe_command = [
        combine_ffprobe_path,
        '-v', 'error',
        '-select_streams', 'a',
        '-show_entries', 'stream=codec_type',
        '-of', 'csv=p=0',
        probe_video_path
    ]
    ffprobe_result = subprocess.run(ffprobe_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    return bool(ffprobe_result.stdout.strip())

# endregion

# region FFMPEG
# Video processing functions that use settings from the UI

def run_ffmpeg(ffmpeg_command, combine_log_callback, ffmpeg_step_description="ffmpeg"):
    """Run an ffmpeg command, log errors, return True on success."""
    combine_ffmpeg_result = subprocess.run(ffmpeg_command, capture_output=True, text=True)
    if combine_ffmpeg_result.returncode != 0:
        combine_log_callback(f"ERROR ({ffmpeg_step_description}): {combine_ffmpeg_result.stderr[:500]}")
        return False
    return True

def speed_up_video(speedup_input_path, speedup_output_path, speed_factor, combine_settings, combine_log_callback):
    video_speed_filter = f"setpts=PTS/{speed_factor}"
    
    def build_atempo_chain(atempo_factor):
        atempo_chain_parts = []
        # atempo only accepts values between 0.5 and 2.0; chain if needed.
        while atempo_factor > 2.0:
            atempo_chain_parts.append("atempo=2.0")
            atempo_factor /= 2.0
        while atempo_factor < 0.5:
            atempo_chain_parts.append("atempo=0.5")
            atempo_factor /= 0.5
        atempo_chain_parts.append(f"atempo={atempo_factor:.2f}")
        return ",".join(atempo_chain_parts)
    
    combine_log_callback("Speeding up video...")
    if has_audio(speedup_input_path, combine_settings["ffmpeg_path"]):
        audio_tempo_filter = build_atempo_chain(speed_factor)
        ffmpeg_filter_complex = f"[0:v]{video_speed_filter}[v];[0:a]{audio_tempo_filter}[a]"
        ffmpeg_command = [
            combine_settings["ffmpeg_path"],
            '-i', speedup_input_path,
            '-filter_complex', ffmpeg_filter_complex,
            '-map', "[v]",
            '-map', "[a]",
            '-r', combine_settings["frame_rate"],
            '-c:v', 'libx264',
            '-pix_fmt', 'yuv420p',
            '-c:a', 'aac',
            '-ar', '44100',
            '-ac', '2',
            '-b:a', '128k',
            speedup_output_path
        ]
    else:
        # No audio: process only video.
        ffmpeg_filter_complex = f"[0:v]{video_speed_filter}[v]"
        ffmpeg_command = [
            combine_settings["ffmpeg_path"],
            '-i', speedup_input_path,
            '-filter_complex', ffmpeg_filter_complex,
            '-map', "[v]",
            '-r', combine_settings["frame_rate"],
            '-c:v', 'libx264',
            '-pix_fmt', 'yuv420p',
            speedup_output_path
        ]
    if not run_ffmpeg(ffmpeg_command, combine_log_callback, "speed up"):
        return
    combine_log_callback("Finished speeding up video.")

# endregion

# region COMBINE
def process_videos(video_input_folder, combine_settings, combine_log_callback, combine_progress_callback, combine_log_widget):
    temp_combine_folder = os.path.join(video_input_folder, "_temp_combine")
    intermediate_video_path = os.path.join(video_input_folder, "combined_video.mp4")
    final_video_path = os.path.join(video_input_folder, "final_video.mp4")
    os.makedirs(temp_combine_folder, exist_ok=True)
    
    combine_video_names = sorted([combine_video_name for combine_video_name in os.listdir(video_input_folder)
                   if combine_video_name.lower().endswith(('.mp4', '.avi', '.mov', '.mkv', '.webm', '.wmv', '.flv', '.ts'))])
    if not combine_video_names:
        combine_log_callback("No video files found in the selected folder.")
        return
    
    total_progress_steps = len(combine_video_names) + 2  # conversion for each + combine + optional speed-up
    current_progress_percent = 0
    tqdm_text_redirect = TqdmToText(combine_log_widget)
    combine_log_callback(f"Starting conversion of {len(combine_video_names)} videos...")
    
    # --- Convert videos ---
    for combine_video_name in tqdm(combine_video_names, desc="Converting videos", file=tqdm_text_redirect):
        convert_input_path = os.path.join(video_input_folder, combine_video_name)
        convert_output_path = os.path.join(temp_combine_folder, combine_video_name)
        
        # Build filter chain: remove initial frames if requested,
        # then scale to fit , preserving aspect ratio and pad with black.
        video_filter_chain = ""
        if combine_settings["remove_first_frames"] and int(combine_settings["frames_to_remove"]) > 0:
            video_filter_chain += f"select='gte(n,{combine_settings['frames_to_remove']})',setpts=PTS-STARTPTS,"
        video_filter_chain += (
            f"scale={combine_settings['video_width']}:{combine_settings['video_height']}:force_original_aspect_ratio=decrease,"
            f"pad={combine_settings['video_width']}:{combine_settings['video_height']}:(ow-iw)/2:(oh-ih)/2,setsar=1"
        )
        
        ffmpeg_command = [
            combine_settings["ffmpeg_path"],
            '-fflags', '+genpts',
            '-i', convert_input_path,
            '-vf', video_filter_chain,
            '-r', combine_settings["frame_rate"],
            '-c:v', 'libx264',
            '-pix_fmt', 'yuv420p',
            # Force audio re-encoding:
            '-c:a', 'aac',
            '-ar', '44100',
            '-ac', '2',
            '-b:a', '128k',
            convert_output_path
        ]
        combine_log_callback(f"Converting {combine_video_name} ...")
        if not run_ffmpeg(ffmpeg_command, combine_log_callback, f"convert {combine_video_name}"):
            continue
        combine_log_callback(f"Finished converting {combine_video_name}.")
        
        current_progress_percent += (100 / total_progress_steps)
        combine_progress_callback(current_progress_percent)
    
    # --- Combine videos ---
    combine_log_callback("Combining videos...")
    concat_list_file_path = os.path.join(video_input_folder, "_file_list.txt")
    with open(concat_list_file_path, "w", encoding="utf-8") as concat_list_file_handle:
        for combine_video_name in combine_video_names:
            temp_video_path = os.path.join(temp_combine_folder, combine_video_name)
            if os.path.exists(temp_video_path):
                concat_list_file_handle.write(f"file '{temp_video_path}'\n")
    
    ffmpeg_command = [
        combine_settings["ffmpeg_path"],
        '-f', 'concat',
        '-safe', '0',
        '-i', concat_list_file_path,
        '-c:v', 'libx264',
        '-crf', combine_settings["crf"],
        '-preset', 'medium',
        '-r', combine_settings["frame_rate"],
        # Re-encode audio consistently:
        '-c:a', 'aac',
        '-ar', '44100',
        '-ac', '2',
        '-b:a', '128k',
        intermediate_video_path
    ]
    if not run_ffmpeg(ffmpeg_command, combine_log_callback, "combine"):
        os.remove(concat_list_file_path)
        return
    os.remove(concat_list_file_path)
    current_progress_percent += (100 / total_progress_steps)
    combine_progress_callback(current_progress_percent)
    combine_log_callback("Finished combining videos.")
    
    # --- Speed-up if requested ---
    if float(combine_settings["speed_up_factor"]) != 1.0:
        combine_log_callback("Speeding up video...")
        speed_up_video(intermediate_video_path, final_video_path, float(combine_settings["speed_up_factor"]), combine_settings, combine_log_callback)
        os.remove(intermediate_video_path)
        current_progress_percent += (100 / total_progress_steps)
        combine_progress_callback(current_progress_percent)
    else:
        final_video_path = intermediate_video_path

    # --- Clean up temporary files ---
    # Targeted cleanup of only the files this tool created (no recursive deletes).
    for combine_video_name in combine_video_names:
        temp_video_path = os.path.join(temp_combine_folder, combine_video_name)
        if os.path.exists(temp_video_path):
            os.remove(temp_video_path)
    try:
        os.rmdir(temp_combine_folder)
    except OSError:
        pass
    
    combine_log_callback("Processing complete!")
    combine_log_callback("Final video saved as: " + final_video_path)

# endregion

# region UI

def main():
    combine_dark_bg_color = "#2e2e2e"
    combine_dark_fg_color = "#ffffff"
    combine_accent_bg_color = "#3e3e3e"

    combine_gui_root = tk.Tk()
    combine_gui_root.title("Video Combiner Tool")
    combine_gui_root.configure(bg=combine_dark_bg_color)

    combine_ttk_style = ttk.Style(combine_gui_root)
    combine_ttk_style.theme_use("clam")
    combine_ttk_style.configure("TLabel", background=combine_dark_bg_color, foreground=combine_dark_fg_color)
    combine_ttk_style.configure("TButton", background=combine_accent_bg_color, foreground=combine_dark_fg_color)
    combine_ttk_style.configure("TEntry", fieldbackground=combine_accent_bg_color, foreground=combine_dark_fg_color)
    combine_ttk_style.configure("TCheckbutton", background=combine_dark_bg_color, foreground=combine_dark_fg_color)
    combine_ttk_style.configure("TLabelframe", background=combine_dark_bg_color, foreground=combine_dark_fg_color)
    combine_ttk_style.configure("TLabelframe.Label", background=combine_dark_bg_color, foreground=combine_dark_fg_color)
    combine_ttk_style.configure("Horizontal.TProgressbar", background=combine_accent_bg_color)

    # --- Global Settings Frame ---
    combine_settings_frame = ttk.LabelFrame(combine_gui_root, text="Global Settings")
    combine_settings_frame.pack(padx=10, pady=5, fill="x")
    combine_settings_frame.configure(style="TLabelframe")

    # FFMPEG Path
    ffmpeg_path_label = ttk.Label(combine_settings_frame, text="FFmpeg Path:")
    ffmpeg_path_label.grid(row=0, column=0, sticky="e", padx=5, pady=2)
    ffmpeg_path_entry = ttk.Entry(combine_settings_frame, width=50)
    ffmpeg_path_entry.insert(0, shutil.which("ffmpeg") or "ffmpeg")
    ffmpeg_path_entry.grid(row=0, column=1, padx=5, pady=2)
    ffmpeg_browse_button = ttk.Button(combine_settings_frame, text="Browse", command=lambda: browse_ffmpeg(ffmpeg_path_entry))
    ffmpeg_browse_button.grid(row=0, column=2, padx=5, pady=2)

    # Video Width
    video_width_label = ttk.Label(combine_settings_frame, text="Video Width:")
    video_width_label.grid(row=1, column=0, sticky="e", padx=5, pady=2)
    video_width_entry = ttk.Entry(combine_settings_frame, width=10)
    video_width_entry.insert(0, "1920")
    video_width_entry.grid(row=1, column=1, sticky="w", padx=5, pady=2)

    # Video Height
    video_height_label = ttk.Label(combine_settings_frame, text="Video Height:")
    video_height_label.grid(row=2, column=0, sticky="e", padx=5, pady=2)
    video_height_entry = ttk.Entry(combine_settings_frame, width=10)
    video_height_entry.insert(0, "1280")
    video_height_entry.grid(row=2, column=1, sticky="w", padx=5, pady=2)

    # Frame Rate
    frame_rate_label = ttk.Label(combine_settings_frame, text="Frame Rate:")
    frame_rate_label.grid(row=3, column=0, sticky="e", padx=5, pady=2)
    frame_rate_entry = ttk.Entry(combine_settings_frame, width=10)
    frame_rate_entry.insert(0, "30")
    frame_rate_entry.grid(row=3, column=1, sticky="w", padx=5, pady=2)

    # CRF
    crf_label = ttk.Label(combine_settings_frame, text="CRF:")
    crf_label.grid(row=4, column=0, sticky="e", padx=5, pady=2)
    crf_entry = ttk.Entry(combine_settings_frame, width=10)
    crf_entry.insert(0, "21")
    crf_entry.grid(row=4, column=1, sticky="w", padx=5, pady=2)

    # Remove First Frames Checkbox
    remove_first_frames_var = tk.BooleanVar()
    remove_first_frames_var.set(True)
    remove_first_frames_check = ttk.Checkbutton(combine_settings_frame, text="Remove First Frames", variable=remove_first_frames_var)
    remove_first_frames_check.grid(row=5, column=0, columnspan=2, sticky="w", padx=5, pady=2)

    # Frames to Remove
    frames_to_remove_label = ttk.Label(combine_settings_frame, text="Frames to Remove:")
    frames_to_remove_label.grid(row=6, column=0, sticky="e", padx=5, pady=2)
    frames_to_remove_entry = ttk.Entry(combine_settings_frame, width=10)
    frames_to_remove_entry.insert(0, "10")
    frames_to_remove_entry.grid(row=6, column=1, sticky="w", padx=5, pady=2)

    # Speed Up Factor
    speed_up_factor_label = ttk.Label(combine_settings_frame, text="Speed Up Factor:")
    speed_up_factor_label.grid(row=7, column=0, sticky="e", padx=5, pady=2)
    speed_up_factor_entry = ttk.Entry(combine_settings_frame, width=10)
    speed_up_factor_entry.insert(0, "1.0")
    speed_up_factor_entry.grid(row=7, column=1, sticky="w", padx=5, pady=2)

    # --- Folder selection for input videos ---
    input_folder_frame = tk.Frame(combine_gui_root, bg=combine_dark_bg_color)
    input_folder_frame.pack(pady=10, padx=10, fill="x")
    input_folder_label = tk.Label(input_folder_frame, text="Input Folder:", bg=combine_dark_bg_color, fg=combine_dark_fg_color)
    input_folder_label.pack(side="left", padx=5)
    input_folder_entry = ttk.Entry(input_folder_frame, width=50)
    input_folder_entry.pack(side="left", padx=5)
    browse_folder_button = ttk.Button(input_folder_frame, text="Browse", command=lambda: browse_folder(input_folder_entry))
    browse_folder_button.pack(side="left", padx=5)

    # --- Start button ---
    start_processing_button = ttk.Button(combine_gui_root, text="Start Processing")
    start_processing_button.pack(pady=10)

    # --- Progress bar ---
    combine_progress_bar = ttk.Progressbar(combine_gui_root, orient="horizontal", length=400, mode="determinate", style="Horizontal.TProgressbar")
    combine_progress_bar.pack(pady=10)
    combine_progress_bar["maximum"] = 100

    # --- Log output with scrollbar ---
    combine_log_frame = tk.Frame(combine_gui_root, bg=combine_dark_bg_color)
    combine_log_frame.pack(padx=10, pady=10, fill="both", expand=True)
    combine_log_widget = tk.Text(combine_log_frame, height=15, bg=combine_accent_bg_color, fg=combine_dark_fg_color, insertbackground=combine_dark_fg_color)
    combine_log_widget.pack(side="left", fill="both", expand=True)
    combine_log_scrollbar = tk.Scrollbar(combine_log_frame, command=combine_log_widget.yview, bg=combine_dark_bg_color)
    combine_log_scrollbar.pack(side="right", fill="y")
    combine_log_widget.config(yscrollcommand=combine_log_scrollbar.set)

    # --- Wire up callbacks that reference local widgets ---
    def log_message(combine_log_text):
        """Append a message to the log text widget in a thread-safe way."""
        combine_log_widget.after(0, lambda: (combine_log_widget.insert("end", combine_log_text + "\n"),
                                       combine_log_widget.see("end")))

    def update_progress(progress_percent_value):
        """Set the progress bar to a given value (0 to 100)."""
        combine_progress_bar.after(0, lambda: combine_progress_bar.config(value=progress_percent_value))

    def process_videos_thread(thread_input_folder, thread_combine_settings):
        process_videos(thread_input_folder, thread_combine_settings, log_message, update_progress, combine_log_widget)
        start_processing_button.config(state="normal")

    def validate_positive_int(validated_text_value, field_display_name):
        try:
            validated_int_value = int(validated_text_value)
            if validated_int_value <= 0:
                raise ValueError
            return validated_int_value
        except (ValueError, TypeError):
            log_message(f"ERROR: {field_display_name} must be a positive integer (got '{validated_text_value}')")
            return None

    def validate_positive_float(validated_text_value, field_display_name):
        try:
            validated_float_value = float(validated_text_value)
            if validated_float_value <= 0:
                raise ValueError
            return validated_float_value
        except (ValueError, TypeError):
            log_message(f"ERROR: {field_display_name} must be a positive number (got '{validated_text_value}')")
            return None

    def start_processing():
        selected_input_folder = input_folder_entry.get()
        if not selected_input_folder:
            log_message("Please select an input folder.")
            return
        if not os.path.isdir(selected_input_folder):
            log_message(f"ERROR: Input folder does not exist: {selected_input_folder}")
            return

        # Validate numeric fields
        validation_field_entries = [
            (video_width_entry.get(), "Video Width", validate_positive_int),
            (video_height_entry.get(), "Video Height", validate_positive_int),
            (frame_rate_entry.get(), "Frame Rate", validate_positive_int),
            (crf_entry.get(), "CRF", validate_positive_int),
            (speed_up_factor_entry.get(), "Speed Up Factor", validate_positive_float),
        ]
        if remove_first_frames_var.get():
            validation_field_entries.append((frames_to_remove_entry.get(), "Frames to Remove", validate_positive_int))

        for field_text_value, field_display_name, field_validator_func in validation_field_entries:
            if field_validator_func(field_text_value, field_display_name) is None:
                return

        combine_settings = {
            "ffmpeg_path": ffmpeg_path_entry.get(),
            "video_width": video_width_entry.get(),
            "video_height": video_height_entry.get(),
            "frame_rate": frame_rate_entry.get(),
            "crf": crf_entry.get(),
            "remove_first_frames": remove_first_frames_var.get(),
            "frames_to_remove": frames_to_remove_entry.get(),
            "speed_up_factor": speed_up_factor_entry.get()
        }

        start_processing_button.config(state="disabled")
        threading.Thread(target=process_videos_thread, args=(selected_input_folder, combine_settings), daemon=True).start()

    start_processing_button.config(command=start_processing)

    # Start the GUI event loop
    combine_gui_root.mainloop()

# endregion

# region BROWSE

def browse_folder(folder_path_entry):
    combine_selected_folder = filedialog.askdirectory()
    if combine_selected_folder:
        folder_path_entry.delete(0, tk.END)
        folder_path_entry.insert(0, combine_selected_folder)


def browse_ffmpeg(ffmpeg_executable_entry):
    combine_selected_ffmpeg = filedialog.askopenfilename(filetypes=[("FFmpeg executable", "*.exe")])
    if combine_selected_ffmpeg:
        ffmpeg_executable_entry.delete(0, tk.END)
        ffmpeg_executable_entry.insert(0, combine_selected_ffmpeg)

# endregion

# region MAIN
if __name__ == "__main__":
    main()
# endregion
