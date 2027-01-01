"""
IMAGE and VIDEO COMPOSITOR

Given an input image and a video, this tool composites the video
onto a specific region of the image and outputs an animated looping WebP.
The video's first frame is used as a template, and multi-scale template matching is performed to determine the proper scale and placement. 
It is assumed that the video frame is a cropped (smaller) version of a region in the input image.
The UI is set to dark mode, includes an input for a desired output scale,
checkboxes to enable PingPong looping and auto-crop the video, and options to control
the refinement search range.
The techniques are as follows (with a coarse pass, a separate threaded refinement phase, and optional auto-cropping)
The final animated WebP is saved in the same folder as the input image with a
"_anim" suffix.

VERSION:: 20261220
STATUS:: working
DESCRIPTIONSHORT:: Composite a video onto a matched region of an image as an animated WebP.
DESCRIPTIONLONG:: Given an input image and a video, composites the video onto a region
of the image using multi-scale template matching on the video's first frame, with a
threaded refinement pass, optional auto-cropping, pingpong looping, and output scaling.
The final animated WebP is saved next to the input image with an "_anim" suffix.
NAMESHORT:: VIDEO_place_in_image_composite
NAMELONG:: Video In Image Compositor
"""

# region DOCS
# WORKFLOW:
# - load a base image and select a video
# - first video frame is used as a template for multi-scale template matching
#   (assumes the video frame is a cropped smaller version of a region in the image)
# - coarse pass runs synchronously, refinement runs in a separate thread
# - optional autocrop trims black borders from video frames before matching
# - export warps every video frame into the image via the match homography,
#   feathering edges with a blurred mask, and writes a looping animated webp
# endregion

# region IMPORT
import tkinter as tk
from tkinter import filedialog
from tkinter import ttk
from PIL import Image, ImageTk, ImageDraw
import cv2
import numpy as np
import os
import threading
# endregion

# region ENGINE
class VideoCompositor:
    def __init__(self):
        self.compositor_image_cv = None      # Base image (BGR)
        self.compositor_image_pil = None     # Base image (PIL, RGB)
        self.compositor_first_frame_cv = None      # First video frame (BGR)
        self.compositor_bounding_box = None        # (x, y, w, h) for the matched region
        self.compositor_homography = None          # 3x3 transformation: scale + translation
        self.compositor_video_crop_box = None      # Crop rectangle for video frames (if autocrop enabled)
        self.compositor_progress_callback = None    # Callback for progress updates
        self.compositor_refinement_complete_callback = None  # Callback for refinement completion

    def set_callbacks(self, compositor_progress_callback=None, compositor_refinement_complete_callback=None):
        self.compositor_progress_callback = compositor_progress_callback
        self.compositor_refinement_complete_callback = compositor_refinement_complete_callback

    def load_image(self, composite_image_path):
        if not os.path.isfile(composite_image_path):
            raise ValueError("Invalid image path")
        self.compositor_image_cv = cv2.imread(composite_image_path)
        if self.compositor_image_cv is None:
            raise ValueError("Could not load image with OpenCV")
        blue_channel, green_channel, red_channel = cv2.split(self.compositor_image_cv)
        self.compositor_image_pil = Image.fromarray(cv2.merge((red_channel, green_channel, blue_channel)))
        self.compositor_bounding_box = None
        self.compositor_homography = None
        return self.compositor_image_pil, self.compositor_image_cv.shape[:2]

    def auto_crop_frame(self, crop_source_frame):
        grayscale_frame = cv2.cvtColor(crop_source_frame, cv2.COLOR_BGR2GRAY)
        _, threshold_mask = cv2.threshold(grayscale_frame, 15, 255, cv2.THRESH_BINARY)
        nonzero_coords = cv2.findNonZero(threshold_mask)
        if nonzero_coords is None:
            return crop_source_frame, (0, 0, crop_source_frame.shape[1], crop_source_frame.shape[0])
        frame_crop_x, frame_crop_y, frame_crop_width, frame_crop_height = cv2.boundingRect(nonzero_coords)
        cropped_frame = crop_source_frame[frame_crop_y:frame_crop_y+frame_crop_height, frame_crop_x:frame_crop_x+frame_crop_width]
        return cropped_frame, (frame_crop_x, frame_crop_y, frame_crop_width, frame_crop_height)

    # endregion

    # region MATCH
    def find_match(self, match_video_path, autocrop_enabled=True, refine_offset_px=5, refine_scale_percent=5):
        if self.compositor_image_cv is None:
            raise ValueError("Please load an image first")
            
        compositor_video_capture = cv2.VideoCapture(match_video_path)
        frame_read_ok, first_video_frame = compositor_video_capture.read()
        compositor_video_capture.release()
        
        if not frame_read_ok:
            raise ValueError("Could not read first frame from video")
            
        if autocrop_enabled:
            first_video_frame, autocrop_box = self.auto_crop_frame(first_video_frame)
            self.compositor_video_crop_box = autocrop_box
        else:
            self.compositor_video_crop_box = None
            
        self.compositor_first_frame_cv = first_video_frame
        gray_template = cv2.cvtColor(first_video_frame, cv2.COLOR_BGR2GRAY)
        gray_image = cv2.cvtColor(self.compositor_image_cv, cv2.COLOR_BGR2GRAY)
        
        match_template_height, match_template_width = gray_template.shape
        base_image_height, base_image_width = gray_image.shape
        max_scale = min(base_image_width / match_template_width, base_image_height / match_template_height)
        
        # Initial coarse search
        match_best_score = -1
        match_best_scale = 1.0
        match_best_location = (0, 0)
        
        scale_candidates = np.linspace(0.1, max_scale, 20)
        if self.compositor_progress_callback:
            self.compositor_progress_callback(0)
            
        for scale_pass_index, match_scale in enumerate(scale_candidates):
            scaled_template = cv2.resize(gray_template, None, fx=match_scale, fy=match_scale)
            template_match_result = cv2.matchTemplate(gray_image, scaled_template, cv2.TM_CCOEFF_NORMED)
            match_min_val, match_max_val, match_min_loc, match_max_loc = cv2.minMaxLoc(template_match_result)
            
            if match_max_val > match_best_score:
                match_best_score = match_max_val
                match_best_scale = match_scale
                match_best_location = match_max_loc
                
            if self.compositor_progress_callback:
                match_progress_percent = (scale_pass_index + 1) / len(scale_candidates) * 50
                self.compositor_progress_callback(match_progress_percent)
                
        # Start refinement in a separate thread
        threading.Thread(target=self._refine_match,
                       args=(gray_template, gray_image, match_best_scale, match_best_location,
                             float(refine_offset_px), float(refine_scale_percent))).start()
        
        return match_best_score, match_best_location, match_best_scale

    def _refine_match(self, grayscale_template, grayscale_base_image, initial_scale, initial_location, offset_search_range, scale_search_range):
        match_template_height, match_template_width = grayscale_template.shape
        match_best_score = -1
        match_best_scale = initial_scale
        match_best_location = initial_location
        
        scale_min = initial_scale * (1 - scale_search_range/100)
        scale_max = initial_scale * (1 + scale_search_range/100)
        refine_scale_candidates = np.linspace(scale_min, scale_max, 10)
        
        x_min = max(0, initial_location[0] - offset_search_range)
        x_max = min(grayscale_base_image.shape[1], initial_location[0] + offset_search_range)
        y_min = max(0, initial_location[1] - offset_search_range)
        y_max = min(grayscale_base_image.shape[0], initial_location[1] + offset_search_range)
        
        total_refine_steps = len(refine_scale_candidates)
        for refine_pass_index, refine_scale in enumerate(refine_scale_candidates):
            scaled_template = cv2.resize(grayscale_template, None, fx=refine_scale, fy=refine_scale)
            refine_template_height, refine_template_width = scaled_template.shape
            
            # Extract region of interest
            search_roi = grayscale_base_image[int(y_min):int(y_max+refine_template_height), int(x_min):int(x_max+refine_template_width)]
            if search_roi.size == 0:
                continue
                
            template_match_result = cv2.matchTemplate(search_roi, scaled_template, cv2.TM_CCOEFF_NORMED)
            match_min_val, match_max_val, match_min_loc, match_max_loc = cv2.minMaxLoc(template_match_result)
            
            if match_max_val > match_best_score:
                match_best_score = match_max_val
                match_best_scale = refine_scale
                match_best_location = (match_max_loc[0] + x_min, match_max_loc[1] + y_min)
                
            if self.compositor_progress_callback:
                refine_progress_percent = 50 + (refine_pass_index + 1) / total_refine_steps * 50
                self.compositor_progress_callback(refine_progress_percent)
                
        # Calculate final size
        final_scaled_size = (int(match_template_width * match_best_scale), int(match_template_height * match_best_scale))
        
        if self.compositor_refinement_complete_callback:
            self.compositor_refinement_complete_callback(match_best_score, match_best_location, match_best_scale, final_scaled_size)

    # endregion

    # region EXPORT
    def export_animation(self, match_video_path, output_animation_path, pingpong_loop_enabled=False, output_max_dimension=None):
        if self.compositor_homography is None:
            raise ValueError("No homography found. Please run match first.")
        if self.compositor_image_cv is None:
            raise ValueError("Please load an image first.")
            
        compositor_video_capture = cv2.VideoCapture(match_video_path)
        if not compositor_video_capture.isOpened():
            raise ValueError("Could not open video file")
            
        # Get video properties
        compositor_video_fps = compositor_video_capture.get(cv2.CAP_PROP_FPS)
        if compositor_video_fps <= 0:
            compositor_video_fps = 25
            
        base_image_height, base_image_width = self.compositor_image_cv.shape[:2]
        base_bgra = cv2.cvtColor(self.compositor_image_cv, cv2.COLOR_BGR2BGRA)
        base_pil = Image.fromarray(cv2.cvtColor(base_bgra, cv2.COLOR_BGRA2RGBA))
        
        composite_output_frames = []
        while True:
            frame_read_ok, warp_source_frame = compositor_video_capture.read()
            if not frame_read_ok:
                break
                
            if self.compositor_video_crop_box is not None:
                frame_crop_x, frame_crop_y, frame_crop_width, frame_crop_height = self.compositor_video_crop_box
                warp_source_frame = warp_source_frame[frame_crop_y:frame_crop_y+frame_crop_height, frame_crop_x:frame_crop_x+frame_crop_width]
                
            warped_frame = cv2.warpPerspective(warp_source_frame, self.compositor_homography, (base_image_width, base_image_height),
                                         flags=cv2.INTER_LINEAR,
                                         borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            
            # Create and warp the mask
            frame_mask = np.ones((warp_source_frame.shape[0], warp_source_frame.shape[1]), dtype=np.uint8) * 255
            warped_mask = cv2.warpPerspective(frame_mask, self.compositor_homography, (base_image_width, base_image_height),
                                        flags=cv2.INTER_LINEAR,
                                        borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            
            # Feather the mask
            warped_mask = cv2.GaussianBlur(warped_mask, (5, 5), 0)
            
            # Convert to RGBA
            warped_frame_rgba = cv2.cvtColor(warped_frame, cv2.COLOR_BGR2RGBA)
            warped_frame_rgba[:, :, 3] = warped_mask
            
            # Create PIL frame
            warped_frame_pil = Image.fromarray(warped_frame_rgba)
            composite_output_frame = base_pil.copy()
            composite_output_frame.alpha_composite(warped_frame_pil)
            
            if output_max_dimension:
                output_target_size = int(output_max_dimension)
                current_max_dimension = max(composite_output_frame.size)
                if current_max_dimension > output_target_size:
                    output_resize_scale = output_target_size / current_max_dimension
                    resized_output_size = tuple(int(size_dimension * output_resize_scale) for size_dimension in composite_output_frame.size)
                    composite_output_frame = composite_output_frame.resize(resized_output_size, Image.LANCZOS)
                    
            composite_output_frames.append(composite_output_frame)
            
        compositor_video_capture.release()
        
        if pingpong_loop_enabled:
            composite_output_frames.extend(composite_output_frames[-2:0:-1])
            
        if composite_output_frames:
            composite_output_frames[0].save(
                output_animation_path,
                format='WEBP',
                save_all=True,
                append_images=composite_output_frames[1:],
                duration=int(1000/compositor_video_fps),
                loop=0,
                quality=90
            )
        else:
            raise ValueError("No frames were processed from the video")

# endregion

# region UI
class VideoCompositorUI:
    def __init__(self, compositor_window):
        self.compositor_window = compositor_window
        self.compositor_window.title("Video-In-Image Compositor")
        self.video_compositor = VideoCompositor()
        
        # Theme colors
        self.compositor_theme_colors = {
            'bg_color': "#2e2e2e",
            'fg_color': "#ffffff",
            'entry_bg': "#424242",
            'button_bg': "#424242",
            'canvas_bg': "#2e2e2e"
        }
        self.compositor_window.configure(bg=self.compositor_theme_colors['bg_color'])

        # Variables
        self.setup_variables()
        
        # UI Layout
        self.create_ui_elements()
        
        # Set up callbacks
        self.video_compositor.set_callbacks(
            compositor_progress_callback=self.update_progress,
            compositor_refinement_complete_callback=self.on_refinement_complete
        )

    def setup_variables(self):
        self.image_path_var = tk.StringVar()
        self.video_path_var = tk.StringVar()
        self.output_scale_var = tk.StringVar()
        self.pingpong_loop_var = tk.BooleanVar(value=False)
        self.autocrop_var = tk.BooleanVar(value=True)
        self.refine_offset_var = tk.StringVar(value="5")
        self.refine_scale_var = tk.StringVar(value="5")
        self.compositor_progress_var = tk.DoubleVar()
        self.preview_photo_image = None

    def create_ui_elements(self):
        # Image Path Row
        self.create_path_row("Image Path:", self.image_path_var, self.browse_image, 0)
        
        # Video Path Row
        self.create_path_row("Video Path:", self.video_path_var, self.browse_video, 1)
        
        # Output Scale Row
        self.create_scale_row(2)
        
        # Options Row
        self.create_options_row(3)
        
        # Refinement Options
        self.create_refinement_rows(4, 5)
        
        # Action Buttons
        self.create_action_buttons(6)
        
        # Preview Canvas
        self.create_preview_canvas(7)
        
        # Log Area
        self.create_log_area(8)
        
        # Progress Bar
        self.create_progress_bar(9)

    def create_path_row(self, row_label_text, path_string_var, browse_command, layout_grid_row):
        tk.Label(self.compositor_window, text=row_label_text, bg=self.compositor_theme_colors['bg_color'], 
                fg=self.compositor_theme_colors['fg_color']).grid(row=layout_grid_row, column=0, sticky="e", padx=5, pady=5)
        tk.Entry(self.compositor_window, textvariable=path_string_var, width=40,
                bg=self.compositor_theme_colors['entry_bg'], fg=self.compositor_theme_colors['fg_color'],
                insertbackground=self.compositor_theme_colors['fg_color']).grid(row=layout_grid_row, column=1, padx=5, pady=5)
        tk.Button(self.compositor_window, text="Browse", command=browse_command,
                bg=self.compositor_theme_colors['button_bg'], fg=self.compositor_theme_colors['fg_color'],
                activebackground=self.compositor_theme_colors['entry_bg']).grid(row=layout_grid_row, column=2, padx=5, pady=5)

    def create_scale_row(self, layout_grid_row):
        tk.Label(self.compositor_window, text="Output Scale (max dimension):", 
                bg=self.compositor_theme_colors['bg_color'], fg=self.compositor_theme_colors['fg_color']).grid(row=layout_grid_row, column=0, sticky="e", padx=5, pady=5)
        tk.Entry(self.compositor_window, textvariable=self.output_scale_var, width=40,
                bg=self.compositor_theme_colors['entry_bg'], fg=self.compositor_theme_colors['fg_color'],
                insertbackground=self.compositor_theme_colors['fg_color']).grid(row=layout_grid_row, column=1, padx=5, pady=5)

    def create_options_row(self, layout_grid_row):
        tk.Checkbutton(self.compositor_window, text="Autocrop Video", variable=self.autocrop_var,
                    onvalue=True, offvalue=False, selectcolor="#00aa00",
                    command=lambda: self.log_message(f"Autocrop Video set to: {self.autocrop_var.get()}"),
                    bg=self.compositor_theme_colors['bg_color'], fg=self.compositor_theme_colors['fg_color'],
                    activebackground=self.compositor_theme_colors['bg_color']).grid(row=layout_grid_row, column=0, sticky="w", padx=5, pady=5)
        tk.Checkbutton(self.compositor_window, text="PingPong Looping", variable=self.pingpong_loop_var,
                    onvalue=True, offvalue=False, selectcolor="#00aa00",
                    command=lambda: self.log_message(f"PingPong Looping set to: {self.pingpong_loop_var.get()}"),
                    bg=self.compositor_theme_colors['bg_color'], fg=self.compositor_theme_colors['fg_color'],
                    activebackground=self.compositor_theme_colors['bg_color']).grid(row=layout_grid_row, column=1, sticky="w", padx=5, pady=5)

    def create_refinement_rows(self, refine_offset_row, refine_scale_row):
        # Offset Row
        tk.Label(self.compositor_window, text="Refinement Offset (pixels):", 
                bg=self.compositor_theme_colors['bg_color'], fg=self.compositor_theme_colors['fg_color']).grid(row=refine_offset_row, column=0, sticky="e", padx=5, pady=5)
        tk.Entry(self.compositor_window, textvariable=self.refine_offset_var, width=40,
                bg=self.compositor_theme_colors['entry_bg'], fg=self.compositor_theme_colors['fg_color'],
                insertbackground=self.compositor_theme_colors['fg_color']).grid(row=refine_offset_row, column=1, padx=5, pady=5)

        # Scale Row
        tk.Label(self.compositor_window, text="Refinement Scale Variation (%) :", 
                bg=self.compositor_theme_colors['bg_color'], fg=self.compositor_theme_colors['fg_color']).grid(row=refine_scale_row, column=0, sticky="e", padx=5, pady=5)
        tk.Entry(self.compositor_window, textvariable=self.refine_scale_var, width=40,
                bg=self.compositor_theme_colors['entry_bg'], fg=self.compositor_theme_colors['fg_color'],
                insertbackground=self.compositor_theme_colors['fg_color']).grid(row=refine_scale_row, column=1, padx=5, pady=5)

    def create_action_buttons(self, layout_grid_row):
        tk.Button(self.compositor_window, text="Load Image", command=self.load_image,
                bg=self.compositor_theme_colors['button_bg'], fg=self.compositor_theme_colors['fg_color'],
                activebackground=self.compositor_theme_colors['entry_bg']).grid(row=layout_grid_row, column=0, padx=5, pady=5)
        tk.Button(self.compositor_window, text="Find Match & Preview", command=self.find_match_and_preview,
                bg=self.compositor_theme_colors['button_bg'], fg=self.compositor_theme_colors['fg_color'],
                activebackground=self.compositor_theme_colors['entry_bg']).grid(row=layout_grid_row, column=1, padx=5, pady=5)
        tk.Button(self.compositor_window, text="Export Animated WebP", command=self.export_animated_webp,
                bg=self.compositor_theme_colors['button_bg'], fg=self.compositor_theme_colors['fg_color'],
                activebackground=self.compositor_theme_colors['entry_bg']).grid(row=layout_grid_row, column=2, padx=5, pady=5)

    def create_preview_canvas(self, layout_grid_row):
        self.compositor_preview_canvas = tk.Canvas(self.compositor_window, width=500, height=400, bg=self.compositor_theme_colors['canvas_bg'])
        self.compositor_preview_canvas.grid(row=layout_grid_row, column=0, columnspan=3, padx=5, pady=5)
        self.preview_canvas_image_id = None

    def create_log_area(self, layout_grid_row):
        self.compositor_log_widget = tk.Text(self.compositor_window, width=80, height=10, 
                             bg=self.compositor_theme_colors['entry_bg'], fg=self.compositor_theme_colors['fg_color'])
        self.compositor_log_widget.grid(row=layout_grid_row, column=0, columnspan=3, padx=5, pady=5)
        self.compositor_log_widget.config(state=tk.NORMAL)

    def create_progress_bar(self, layout_grid_row):
        self.compositor_progress_bar = ttk.Progressbar(self.compositor_window, variable=self.compositor_progress_var,
                                        orient="horizontal", mode="determinate")
        self.compositor_progress_bar.grid(row=layout_grid_row, column=0, columnspan=3, padx=5, pady=5)
        self.compositor_progress_bar.grid_remove()

    def log_message(self, compositor_log_text):
        self.compositor_log_widget.config(state=tk.NORMAL)
        self.compositor_log_widget.insert(tk.END, compositor_log_text + "\n")
        self.compositor_log_widget.see(tk.END)
        self.compositor_log_widget.config(state=tk.DISABLED)

    def browse_image(self):
        selected_image_path = filedialog.askopenfilename(
            title="Select Image",
            filetypes=[("Image Files", "*.png *.jpg *.jpeg *.bmp *.tiff *.webp"), ("All Files", "*.*")]
        )
        if selected_image_path:
            self.image_path_var.set(selected_image_path)

    def browse_video(self):
        selected_video_path = filedialog.askopenfilename(
            title="Select Video",
            filetypes=[("Video Files", "*.mp4 *.mov *.avi *.mkv"), ("All Files", "*.*")]
        )
        if selected_video_path:
            self.video_path_var.set(selected_video_path)

    def load_image(self):
        try:
            loaded_pil_image, (loaded_image_height, loaded_image_width) = self.video_compositor.load_image(self.image_path_var.get())
            self.display_preview_image(loaded_pil_image)
            default_max_dimension = max(loaded_image_width, loaded_image_height)
            self.output_scale_var.set(str(default_max_dimension))
            self.log_message("Image loaded successfully.")
        except ValueError as image_load_exception:
            self.log_message(f"Error: {str(image_load_exception)}")

    def display_preview_image(self, preview_pil_image, match_bounding_box=None):
        preview_canvas_width = self.compositor_preview_canvas.winfo_width()
        preview_canvas_height = self.compositor_preview_canvas.winfo_height()
        preview_image_width, preview_image_height = preview_pil_image.size
        preview_resize_scale = min(preview_canvas_width / preview_image_width, preview_canvas_height / preview_image_height)
        
        if preview_resize_scale < 1:
            resized_preview_width = int(preview_image_width * preview_resize_scale)
            resized_preview_height = int(preview_image_height * preview_resize_scale)
            preview_pil_image = preview_pil_image.resize((resized_preview_width, resized_preview_height), Image.LANCZOS)
        else:
            resized_preview_width, resized_preview_height = preview_image_width, preview_image_height

        if match_bounding_box is not None:
            overlay_draw_context = ImageDraw.Draw(preview_pil_image)
            preview_box_x, preview_box_y, preview_box_width, preview_box_height = [int(box_coord_value * preview_resize_scale) for box_coord_value in match_bounding_box]
            overlay_draw_context.rectangle([preview_box_x, preview_box_y, preview_box_x + preview_box_width, preview_box_y + preview_box_height], outline="red", width=2)

        self.preview_photo_image = ImageTk.PhotoImage(preview_pil_image)
        if self.preview_canvas_image_id:
            self.compositor_preview_canvas.delete(self.preview_canvas_image_id)
        self.preview_canvas_image_id = self.compositor_preview_canvas.create_image(
            preview_canvas_width // 2, preview_canvas_height // 2,
            image=self.preview_photo_image, anchor=tk.CENTER
        )

    def find_match_and_preview(self):
        if not self.video_path_var.get():
            self.log_message("Error: Invalid video path.")
            return
            
        try:
            self.compositor_progress_bar.grid()
            initial_match_score, initial_match_location, initial_match_scale = self.video_compositor.find_match(
                self.video_path_var.get(),
                autocrop_enabled=self.autocrop_var.get(),
                refine_offset_px=float(self.refine_offset_var.get()),
                refine_scale_percent=float(self.refine_scale_var.get())
            )
            self.log_message(f"Initial match found. Score = {initial_match_score:.3f}, Scale = {initial_match_scale:.3f}")
        except ValueError as match_exception:
            self.log_message(f"Error: {str(match_exception)}")
            self.compositor_progress_bar.grid_remove()

    def export_animated_webp(self):
        try:
            output_animation_path = os.path.splitext(self.image_path_var.get())[0] + "_anim.webp"
            output_max_dimension = int(self.output_scale_var.get()) if self.output_scale_var.get() else None
            
            self.video_compositor.export_animation(
                self.video_path_var.get(),
                output_animation_path,
                pingpong_loop_enabled=self.pingpong_loop_var.get(),
                output_max_dimension=output_max_dimension
            )
            
            self.log_message(f"Animation exported to: {output_animation_path}")
        except ValueError as export_exception:
            self.log_message(f"Error: {str(export_exception)}")

    def update_progress(self, compositor_progress_value):
        self.compositor_progress_var.set(compositor_progress_value)
        self.compositor_window.update_idletasks()

    def on_refinement_complete(self, refined_score, refined_loc, refined_scale, refined_size):
        self.compositor_progress_bar.grid_remove()
        self.log_message(f"Refinement complete. New score = {refined_score:.3f}, Scale = {refined_scale:.3f}")
        
        self.video_compositor.compositor_bounding_box = (refined_loc[0], refined_loc[1], refined_size[0], refined_size[1])
        
        # Create homography matrix
        homography_scale = refined_scale
        translation_x, translation_y = refined_loc
        homography_matrix = np.array([[homography_scale, 0, translation_x],
                      [0, homography_scale, translation_y],
                      [0, 0, 1]], dtype=np.float32)
        self.video_compositor.compositor_homography = homography_matrix
        
        self.display_preview_image(self.video_compositor.compositor_image_pil, match_bounding_box=self.video_compositor.compositor_bounding_box)
        self.log_message("Match found and preview updated.")

# endregion

# region MAIN
def main():
    compositor_gui_root = tk.Tk()
    compositor_gui_root.compositor_app = VideoCompositorUI(compositor_gui_root)
    compositor_gui_root.mainloop()

if __name__ == "__main__":
    main()
# endregion
