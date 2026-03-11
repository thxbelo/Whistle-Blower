// Preloader removal
window.addEventListener('load', function() {
    setTimeout(function() {
        const preloader = document.getElementById('preloader');
        preloader.style.opacity = '0';
        setTimeout(function() {
            preloader.style.display = 'none';
        }, 500);
    }, 1500);
});

// Main DOMContentLoaded handler
document.addEventListener('DOMContentLoaded', function() {
    // ========== Character Counters ==========
    function setupCounter(fieldId, countId, maxLength) {
        const field = document.getElementById(fieldId);
        if (field) {
            field.addEventListener('input', function() {
                const currentLength = this.value.length;
                document.getElementById(countId).textContent = currentLength;
                
                // Optional: Add warning when approaching limit
                if (currentLength > maxLength * 0.9) {
                    document.getElementById(countId).style.color = '#e74c3c';
                } else {
                    document.getElementById(countId).style.color = '';
                }
            });
            // Initialize counter on page load
            document.getElementById(countId).textContent = field.value.length;
        }
    }

    // Initialize all character counters
    setupCounter('id_how_committed', 'howCount', 500);
    setupCounter('id_action_taken', 'actionCount', 500);
    setupCounter('id_specify_other', 'specifyCount', 200);

    // ========== Crime Category Handling ==========
    const crimeCategory = document.getElementById('id_crime_category');
    const specifyOtherGroup = document.getElementById('specifyOtherGroup');
    const specifyOtherInput = document.getElementById('id_specify_other');

    function toggleSpecifyOther() {
        if (crimeCategory.value === 'Other') {
            specifyOtherGroup.style.display = 'block';
            specifyOtherInput.setAttribute('required', 'required');
        } else {
            specifyOtherGroup.style.display = 'none';
            specifyOtherInput.removeAttribute('required');
            specifyOtherInput.value = '';
        }
    }

    // Initialize and set up event listener
    toggleSpecifyOther();
    crimeCategory.addEventListener('change', toggleSpecifyOther);

    // ========== Date Input Formatting ==========
    const whenCommittedInput = document.getElementById('id_when_committed');
    if (whenCommittedInput && whenCommittedInput.type === 'text') {
        whenCommittedInput.addEventListener('input', function(e) {
            let value = this.value.replace(/\D/g, '');
            if (value.length > 2 && value.length <= 4) {
                value = value.substring(0, 2) + '/' + value.substring(2);
            } else if (value.length > 4) {
                value = value.substring(0, 2) + '/' + value.substring(2, 4) + '/' + value.substring(4, 8);
            }
            this.value = value;
        });
    }

    // ========== File Upload Handling ==========
   // File upload handling with clear button
const evidenceInput = document.getElementById('id_evidence');
const fileList = document.getElementById('fileList');
const clearFileBtn = document.querySelector('.clear-file-btn');

// Helper function for file size formatting
function formatFileSize(bytes) {
    if (bytes === 0) return '0 Bytes';
    const k = 1024;
    const sizes = ['Bytes', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
}

// Function to clear the file input
function clearFileInput() {
    evidenceInput.value = '';
    fileList.innerHTML = '';
    clearFileBtn.style.display = 'none';
}

if (evidenceInput && fileList && clearFileBtn) {
    // Show/hide clear button based on file selection
    evidenceInput.addEventListener('change', function() {
        fileList.innerHTML = '';
        
        if (this.files.length > 0) {
            clearFileBtn.style.display = 'inline-block';
            const list = document.createElement('ul');
            list.style.marginTop = '10px';
            list.style.listStyleType = 'none';
            list.style.paddingLeft = '0';
            
            for (let i = 0; i < this.files.length; i++) {
                const file = this.files[i];
                const listItem = document.createElement('li');
                listItem.style.display = 'flex';
                listItem.style.alignItems = 'center';
                listItem.style.marginBottom = '5px';
                listItem.style.padding = '8px';
                listItem.style.backgroundColor = '#f5f5f5';
                listItem.style.borderRadius = '5px';
                
                const fileName = document.createElement('span');
                fileName.textContent = file.name;
                fileName.style.flexGrow = '1';
                fileName.style.fontSize = '14px';
                
                const fileSize = document.createElement('span');
                fileSize.textContent = formatFileSize(file.size);
                fileSize.style.fontSize = '12px';
                fileSize.style.color = '#7f8c8d';
                fileSize.style.marginLeft = '10px';
                
                const removeBtn = document.createElement('button');
                removeBtn.textContent = '×';
                removeBtn.style.background = 'none';
                removeBtn.style.border = 'none';
                removeBtn.style.color = '#e74c3c';
                removeBtn.style.cursor = 'pointer';
                removeBtn.style.fontSize = '16px';
                removeBtn.style.marginLeft = '10px';
                removeBtn.addEventListener('click', function() {
                    listItem.remove();
                    if (list.children.length === 0) {
                        fileList.innerHTML = '';
                        clearFileBtn.style.display = 'none';
                    }
                });
                
                listItem.appendChild(fileName);
                listItem.appendChild(fileSize);
                listItem.appendChild(removeBtn);
                list.appendChild(listItem);
            }
            
            fileList.appendChild(list);
        } else {
            clearFileBtn.style.display = 'none';
        }
    });

    // Clear button functionality
    clearFileBtn.addEventListener('click', clearFileInput);
}
    // Helper function for file size formatting
    function formatFileSize(bytes) {
        if (bytes === 0) return '0 Bytes';
        const k = 1024;
        const sizes = ['Bytes', 'KB', 'MB', 'GB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat (bytes / Math.pow(k, i)).toFixed(1) + ' ' + sizes[i];
    }

    // ========== Thank You Modal Handling ==========
    const thankYouModal = document.getElementById('thankYouModal');
    if (thankYouModal && thankYouModal.style.display === 'block') {
        // Close modal when clicking outside
        window.addEventListener('click', function(event) {
            if (event.target === thankYouModal) {
                thankYouModal.style.display = 'none';
            }
        });
    }
});