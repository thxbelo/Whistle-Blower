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

        // Character counters
        document.getElementById('whereCommitted').addEventListener('input', function() {
            const remaining = 100 - this.value.length;
            document.getElementById('whereCount').textContent = remaining;
        });

        document.getElementById('howCommitted').addEventListener('input', function() {
            const remaining = 500 - this.value.length;
            document.getElementById('howCount').textContent = remaining;
        });

        document.getElementById('actionTaken').addEventListener('input', function() {
            const remaining = 500 - this.value.length;
            document.getElementById('actionCount').textContent = remaining;
        });

        // Date input formatting
        document.getElementById('whenCommitted').addEventListener('input', function(e) {
            let value = this.value.replace(/\D/g, '');
            if (value.length > 2 && value.length <= 4) {
                value = value.substring(0, 2) + '/' + value.substring(2);
            } else if (value.length > 4) {
                value = value.substring(0, 2) + '/' + value.substring(2, 4) + '/' + value.substring(4, 8);
            }
            this.value = value;
        });

        // Show/hide specify field when "Other" is selected
        document.getElementById('crimeCategory').addEventListener('change', function() {
            const specifyGroup = document.getElementById('specifyOtherGroup');
            if (this.value === 'Other') {
                specifyGroup.style.display = 'block';
                document.getElementById('specifyOther').setAttribute('required', 'required');
            } else {
                specifyGroup.style.display = 'none';
                document.getElementById('specifyOther').removeAttribute('required');
            }
        });

        // Character counter for specify other
        document.getElementById('specifyOther').addEventListener('input', function() {
            const remaining = 200 - this.value.length;
            document.getElementById('specifyCount').textContent = remaining;
        });

        // File upload handling
        document.getElementById('browseBtn').addEventListener('click', function() {
            document.getElementById('evidence').click();
        });

        document.getElementById('evidence').addEventListener('change', function() {
            const fileList = document.getElementById('fileList');
            fileList.innerHTML = '';
            
            if (this.files.length > 0) {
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
                        }
                    });
                    
                    listItem.appendChild(fileName);
                    listItem.appendChild(fileSize);
                    listItem.appendChild(removeBtn);
                    list.appendChild(listItem);
                }
                
                fileList.appendChild(list);
            }
        });

        function formatFileSize(bytes) {
            if (bytes === 0) return '0 Bytes';
            const k = 1024;
            const sizes = ['Bytes', 'KB', 'MB', 'GB'];
            const i = Math.floor(Math.log(bytes) / Math.log(k));
            return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
        }

        // Form submission
        document.getElementById('reportForm').addEventListener('submit', function(e) {
            e.preventDefault();
            // Here you would normally handle the form submission
           
            
            // Simulate successful submission
            // window.location.href = 'thank-you.html';
        });
        document.addEventListener('DOMContentLoaded', function () {
        const modal = document.getElementById('thankYouModal');
        const closeBtn = document.getElementById('closeModalBtn');
        const refNumber = document.getElementById('refNumber').textContent;

        if (refNumber && refNumber.trim() !== "") {
            modal.style.display = "block";
        }

        closeBtn.onclick = function () {
            modal.style.display = "none";
        }

        window.onclick = function (event) {
            if (event.target == modal) {
                modal.style.display = "none";
            }
        }
    });
     document.addEventListener("DOMContentLoaded", function () {
        const crimeCategory = document.getElementById("id_crime_category");
        const specifyOtherGroup = document.getElementById("specifyOtherGroup");

        function toggleSpecifyOther() {
            if (crimeCategory.value === "Other") {
                specifyOtherGroup.style.display = "block";
            } else {
                specifyOtherGroup.style.display = "none";
            }
        }

        // Initial check
        toggleSpecifyOther();

        // Listen for changes
        crimeCategory.addEventListener("change", toggleSpecifyOther);
    });