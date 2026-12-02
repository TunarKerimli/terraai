// crop_data.js
// Məlumat Strukturu: Region ID -> Bitki ID -> Uğur faizi və Tövsiyə
const cropDatabase = {
  "oguz": {
    "gilas": { 
      successRate: 68, 
      risk: "Orta", 
      advice: "Oğuz rayonunda gilas üçün uğur faizi 68%-dir. Ehtiyatlı olmaq lazımdır. Yaz aylarında dolu riskinə qarşı torpaq örtüyü istifadə edin və suvarma rejiminə ciddi riayət edin." 
    },
    "findiq": { 
      successRate: 88, 
      risk: "Aşağı", 
      advice: "Oğuz rayounda fındıq üçün iqlim və torpaq şəraiti mükəmməldir. Uğur faizi 88%-dir. Əkin sahəsini genişləndirmək tövsiyə olunur." 
    },
    "bugda": { 
      successRate: 75, 
      risk: "Orta", 
      advice: "Buğda üçün şərait yaxşıdır, lakin gübrələmə cədvəlinə diqqət yetirilməlidir." 
    }
  },
  "qax": {
    "gilas": { successRate: 82, risk: "Aşağı", advice: "Qax rayonu gilas üçün çox əlverişlidir. Suvarma və budama işlərinə fikir verin." },
    "tutun": { successRate: 90, risk: "Aşağı", advice: "Tütün üçün ideal şərait." }
  }
  // Digər rayonlar üçün məlumatları bura əlavə edəcəksən
};