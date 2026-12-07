import os
from PIL import Image
import glob

def folder_to_gif(folder_path, output_gif_path, duration=500, loop=0, resize=None):
    """
    Convert all images in a folder to an animated GIF.
    
    Args:
        folder_path (str): Path to the folder containing images
        output_gif_path (str): Path where the GIF will be saved (e.g., 'output.gif')
        duration (int): Duration of each frame in milliseconds (default: 500ms)
        loop (int): Number of loops (0 = infinite loop, default: 0)
        resize (tuple): Optional resize dimensions as (width, height)
    
    Returns:
        bool: True if successful, False otherwise
    """
    try:
        # Supported image formats
        supported_formats = ['*.jpg', '*.jpeg', '*.png', '*.bmp', '*.tiff', '*.webp']
        
        # Get all image files from the folder
        image_files = []
        for format_ext in supported_formats:
            image_files.extend(glob.glob(os.path.join(folder_path, format_ext)))
            image_files.extend(glob.glob(os.path.join(folder_path, format_ext.upper())))
        
        if not image_files:
            print(f"No supported image files found in {folder_path}")
            return False
        
        # Sort files naturally (handles numeric sequences properly)
        image_files.sort()
        
        print(f"Found {len(image_files)} images")
        
        # Load and process images
        images = []
        for i, img_path in enumerate(image_files):
            try:
                img = Image.open(img_path)
                
                # Convert to RGB if necessary (for PNG with transparency, etc.)
                if img.mode != 'RGB':
                    img = img.convert('RGB')
                
                # Resize if specified
                if resize:
                    img = img.resize(resize, Image.Resampling.LANCZOS)
                
                images.append(img)
                print(f"Processed: {os.path.basename(img_path)} ({i+1}/{len(image_files)})")
                
            except Exception as e:
                print(f"Error processing {img_path}: {e}")
                continue
        
        if not images:
            print("No images could be processed")
            return False
        
        # Save as GIF
        images[0].save(
            output_gif_path,
            save_all=True,
            append_images=images[1:],
            duration=duration,
            loop=loop,
            optimize=True
        )
        
        print(f"GIF created successfully: {output_gif_path}")
        print(f"Total frames: {len(images)}")
        print(f"Duration per frame: {duration}ms")
        return True
        
    except Exception as e:
        print(f"Error creating GIF: {e}")
        return False

def batch_folder_to_gif(parent_folder, output_folder=None, duration=500, loop=0, resize=None):
    """
    Convert multiple image folders to GIFs (batch processing).
    
    Args:
        parent_folder (str): Path to folder containing subfolders with images
        output_folder (str): Where to save GIFs (default: same as parent_folder)
        duration (int): Duration of each frame in milliseconds
        loop (int): Number of loops (0 = infinite)
        resize (tuple): Optional resize dimensions as (width, height)
    """
    if output_folder is None:
        output_folder = parent_folder
    
    if not os.path.exists(output_folder):
        os.makedirs(output_folder)
    
    # Process each subfolder
    for subfolder in os.listdir(parent_folder):
        subfolder_path = os.path.join(parent_folder, subfolder)
        
        if os.path.isdir(subfolder_path):
            gif_name = f"{subfolder}.gif"
            gif_path = os.path.join(output_folder, gif_name)
            
            print(f"\nProcessing folder: {subfolder}")
            folder_to_gif(subfolder_path, gif_path, duration, loop, resize)

# Example usage
if __name__ == "__main__":
    # Basic usage - convert one folder to GIF
    folder_to_gif(
        folder_path="./image_frames",
        output_gif_path="./animation.gif",
        duration=200,  # 200ms per frame
        resize=(800, 600)  # Optional resizing
    )
    
    # Batch processing - convert multiple folders
    # batch_folder_to_gif(
    #     parent_folder="./animations",
    #     output_folder="./gifs",
    #     duration=300
    # )