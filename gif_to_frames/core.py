from PIL import Image
import os
from datetime import datetime

def gif_to_images(gif_path, output_dir=None, image_format='PNG'):
    """
    Extract individual frames from a GIF and save them as separate images.
    
    Args:
        gif_path (str): Path to the input GIF file
        output_dir (str): Directory to save the extracted images (optional)
        image_format (str): Output image format ('PNG', 'JPEG', etc.)
    
    Returns:
        list: List of paths to the saved image files
    """
    # Open the GIF file
    gif = Image.open(gif_path)
    
    # Create output directory if not specified
    if output_dir is None:
        output_dir = os.path.dirname(gif_path)  # Use same directory as GIF file
    
    # Ensure output directory exists and is absolute path
    output_dir = os.path.abspath(output_dir)
    
    # Create timestamped subfolder inside the output directory
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    frame_folder = f"output_frame_{timestamp}"
    full_output_path = os.path.join(output_dir, frame_folder)
    
    # Create the frame folder if it doesn't exist
    os.makedirs(full_output_path, exist_ok=True)
    
    saved_files = []
    frame_count = 0
    
    # Get total number of frames for progress calculation
    try:
        total_frames = gif.n_frames
    except AttributeError:
        # Fallback for older PIL versions
        total_frames = 1
        try:
            while True:
                gif.seek(gif.tell() + 1)
                total_frames += 1
        except EOFError:
            pass
        gif.seek(0)  # Reset to first frame
    
    try:
        while True:
            # Save current frame
            frame_filename = f"frame_{frame_count:04d}.{image_format.lower()}"
            frame_path = os.path.join(full_output_path, frame_filename)
            
            # Convert to RGB if saving as JPEG (JPEG doesn't support transparency)
            if image_format.upper() == 'JPEG':
                frame = gif.convert('RGB')
            else:
                frame = gif.convert('RGBA')
            
            frame.save(frame_path, image_format)
            saved_files.append(frame_path)
            
            frame_count += 1
            
            # Move to next frame
            gif.seek(gif.tell() + 1)
            
    except EOFError:
        # End of GIF reached
        pass
    
    print(f"Extracted {frame_count} frames from {gif_path}")
    print(f"Frames saved in: {full_output_path}")
    
    return saved_files

# Example usage:
if __name__ == "__main__":
    # Extract frames from a GIF
    gif_file = "input.gif"  # Replace with your GIF file path
    
    # Method 1: Use default settings
    frames = gif_to_images(gif_file)
    
    # Method 2: Specify custom output directory and format
    # frames = gif_to_images(gif_file, output_dir="my_frames", image_format="JPEG")